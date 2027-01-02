import frappe
from frappe import _
from frappe.query_builder.functions import Count, Sum
from frappe.utils import escape_html
from frappe.utils.data import cint, flt
from pypika.functions import Replace
from pypika.terms import Criterion

from commera.discounts.allocations import get_allocations
from commera.discounts.cart_context import get_cart_context
from commera.discounts.holds import (
	FIRST_ORDER,
	add_holds,
	get_first_order_discounts,
	get_holds,
	is_held_by_same_shopper,
	release_holds,
)
from commera.events.outbox import fire_event
from commera.platform.db import latest_committed_reads


class DiscountLimitError(frappe.ValidationError):
	pass


def has_used_before(
	discount: str, cart, excluded_orders: list[str] | None = None, for_update: bool = False
) -> bool:
	use = frappe.qb.DocType("Commera Discount Use")
	identity = get_identity_condition(use, cart)
	if identity is None:
		return False
	query = frappe.qb.from_(use).select(use.name).where((use.discount == discount) & identity).limit(1)
	if excluded_orders:
		query = query.where(use.sales_order.notin(excluded_orders))
	if for_update:
		query = query.for_update()
	return bool(query.run()) or is_held_by_same_shopper(
		cart, get_holds(cart, {"discount": discount}, for_update=for_update)
	)


def get_identity_condition(table, cart):
	conditions = []
	if cart.customer:
		conditions.append(table.customer == cart.customer)
	if cart.email:
		conditions.append(table.email == cart.email)
	if cart.phone:
		conditions.append(without_separators(table.phone) == cart.phone)
	return Criterion.any(conditions) if conditions else None


def without_separators(phone):
	"""Phones are stored as typed or as +966 500000001; CartContext.phone has no separators."""
	return Replace(Replace(phone, " ", ""), "-", "")


def is_first_order(cart) -> bool:
	# Draft orders count: cash on delivery stays draft.
	sales_order = frappe.qb.DocType("Sales Order")
	address = frappe.qb.DocType("Address")
	matches = []
	if cart.customer:
		matches.append(sales_order.customer == cart.customer)
	if cart.email:
		matches.append(sales_order.contact_email == cart.email)
	if cart.phone:
		same_phone = (
			frappe.qb.from_(address)
			.select(address.name)
			.where(without_separators(address.phone) == cart.phone)
		)
		matches.append(without_separators(sales_order.contact_mobile) == cart.phone)
		matches.append(without_separators(sales_order.contact_phone) == cart.phone)
		matches.append(sales_order.customer_address.isin(same_phone))
		matches.append(sales_order.shipping_address_name.isin(same_phone))
	for match in matches:
		query = (
			frappe.qb.from_(sales_order)
			.select(sales_order.name)
			.where(match & (sales_order.docstatus < 2) & (sales_order.order_type == "Shopping Cart"))
			.limit(1)
		)
		if cart.doc.doctype == "Sales Order" and cart.doc.name:
			query = query.where(sales_order.name != cart.doc.name)
		if query.run():
			return False
	return True


def has_claimed_first_order(cart, discounts: list[str], *, for_update: bool = False) -> bool:
	"""Whether the shopper has another order, or another open payment, with a first order discount."""
	if is_held_by_same_shopper(cart, get_holds(cart, {"discount": discounts}, for_update=for_update)):
		return True
	if not for_update:
		return False
	# is_first_order reads this request's snapshot, which misses an order placed since it began.
	use = frappe.qb.DocType("Commera Discount Use")
	sales_order = frappe.qb.DocType("Sales Order")
	identity = get_identity_condition(use, cart)
	return identity is not None and bool(
		frappe.qb.from_(use)
		.join(sales_order)
		.on(sales_order.name == use.sales_order)
		.select(use.name)
		.where(use.discount.isin(discounts) & identity & (sales_order.docstatus < 2))
		.where(use.sales_order != (cart.doc.name or ""))
		.limit(1)
		.for_update()
		.run()
	)


def get_earlier_orders(sales_order) -> list[str]:
	orders = []
	name = sales_order.amended_from
	while name:
		orders.append(name)
		name = frappe.db.get_value("Sales Order", name, "amended_from")
	return orders


def get_discount_amounts(doc) -> dict[tuple[str, str | None], float]:
	amounts = {}
	for allocation in get_allocations(doc):
		key = (allocation["discount"], allocation.get("code"))
		amounts[key] = amounts.get(key, 0) + flt(allocation["amount"])
	return amounts


def check_discount_capacity(sales_order, *, for_update: bool, strict: bool = True):
	"""Check current limits before opening a payment and again at order insertion.
	When not strict, a reached limit comes back as a message instead of an error."""
	amounts = get_discount_amounts(sales_order)
	if not amounts:
		return {}, {}, [], []

	# An amended order is the same placement as the order it replaces, so it keeps that order's uses.
	earlier_orders = get_earlier_orders(sales_order) if sales_order.amended_from else []
	conversion_rate = flt(sales_order.conversion_rate) or 1
	base_amounts = {}
	for (discount, _code), amount in amounts.items():
		base_amounts[discount] = base_amounts.get(discount, 0) + flt(amount * conversion_rate, 2)
	breaches = validate_discount_limits(
		sales_order, amounts, base_amounts, earlier_orders, for_update=for_update, strict=strict
	)
	return amounts, base_amounts, earlier_orders, breaches


def record_discount_uses(sales_order, method=None):
	# A captured payment cannot be refused here: the shopper has paid, so the order keeps its discount.
	paid = bool(sales_order.flags.get("commera_paid_capture"))
	amounts, base_amounts, earlier_orders, breaches = check_discount_capacity(
		sales_order, for_update=True, strict=not paid
	)
	if not amounts:
		return
	note_exceeded_limits(sales_order, breaches)
	cart = get_cart_context(sales_order)
	if cart.quotation_name:
		release_holds({"quotation": cart.quotation_name})
	conversion_rate = flt(sales_order.conversion_rate) or 1
	if earlier_orders and frappe.db.exists("Commera Discount Use", {"sales_order": ["in", earlier_orders]}):
		return

	for (discount, code), amount in amounts.items():
		frappe.get_doc(
			{
				"doctype": "Commera Discount Use",
				"discount": discount,
				"code": code,
				"sales_order": sales_order.name,
				"amount": amount,
				"order_total": flt(sales_order.grand_total),
				"base_amount": flt(amount * conversion_rate, 2),
				"base_order_total": flt(sales_order.base_grand_total),
				"customer": sales_order.customer,
				"email": (sales_order.contact_email or "").lower() or None,
				"phone": cart.phone,
			}
		).insert(ignore_permissions=True)
	add_usage(base_amounts, {code for _discount, code in amounts if code}, flt(sales_order.base_grand_total))
	for (discount, code), amount in amounts.items():
		fire_event(
			"discount_used",
			"Sales Order",
			sales_order.name,
			data={"discount": discount, "code": code, "amount": amount},
			key=f"{discount}-{code or ''}",
		)


def hold_discounts(quotation) -> list[str]:
	"""Hold what this checkout takes of each limited discount, and refuse it when nothing is left.
	The locks last until the caller commits, which it must do before it calls a gateway."""
	conversion_rate = flt(quotation.conversion_rate) or 1
	limited = {
		(discount, code): flt(amount * conversion_rate, 2)
		for (discount, code), amount in get_discount_amounts(quotation).items()
		if is_limited(discount, code)
	}
	if not limited:
		return []
	check_discount_capacity(quotation, for_update=True)
	return add_holds(quotation.name, get_cart_context(quotation), limited)


def is_limited(discount_name: str, code: str | None) -> bool:
	discount = frappe.get_cached_doc("Commera Discount", discount_name)
	return bool(
		discount.usage_limit
		or flt(discount.budget)
		or discount.once_per_customer
		or discount.eligibility == FIRST_ORDER
		or (code and frappe.get_cached_value("Commera Discount Code", code, "is_generated"))
	)


def note_exceeded_limits(sales_order, breaches: list[str]):
	if not breaches:
		return
	note = _("The payment was already captured, so this order keeps its discount past the limit: {0}")
	sales_order.add_comment("Comment", escape_html(note.format(" ".join(breaches))))


@latest_committed_reads()
def validate_discount_limits(
	sales_order,
	amounts: dict,
	base_amounts: dict,
	earlier_orders: list[str],
	*,
	for_update: bool = True,
	strict: bool = True,
) -> list[str]:
	# A locking read waits for a concurrent placement and sees its commit; a plain read would not (REPEATABLE READ).
	breaches = []

	def breach(message: str):
		if strict:
			frappe.throw(message, DiscountLimitError)
		breaches.append(message)

	cart = get_cart_context(sales_order)
	labels = {discount: code for discount, code in amounts}
	first_order_discounts = get_first_order_discounts()
	claims_first_order = not earlier_orders and not base_amounts.keys().isdisjoint(first_order_discounts)
	# A first order takes one of these discounts, so two checkouts with different ones must also wait in line.
	locked_discounts = set(first_order_discounts) if claims_first_order and for_update else set()
	for discount_name in sorted(locked_discounts | set(base_amounts)):
		counters = frappe.db.get_value(
			"Commera Discount",
			discount_name,
			["times_used", "discount_given"],
			as_dict=True,
			for_update=for_update,
		)
		if discount_name not in base_amounts:
			continue
		discount = frappe.get_cached_doc("Commera Discount", discount_name)
		label = labels[discount_name] or discount.title
		earlier_uses, earlier_amount = get_earlier_usage({"discount": discount_name}, earlier_orders)
		holds = get_holds(cart, {"discount": discount_name}, for_update=for_update)
		used = cint(counters.times_used) - earlier_uses + len(holds)
		if discount.usage_limit and used >= cint(discount.usage_limit):
			breach(_("{0} has been used up by other orders.").format(label))
		if flt(discount.budget):
			budget = flt(discount.budget) * discount.get_company_exchange_rate()
			held = sum(flt(hold.base_amount) for hold in holds)
			given = flt(counters.discount_given) - earlier_amount + held + base_amounts[discount_name]
			if flt(given, 2) > flt(budget, 2):
				breach(_("{0} has run out of budget.").format(label))
		if discount.once_per_customer and has_used_before(
			discount_name, cart, earlier_orders, for_update=for_update
		):
			breach(_("This customer has already used {0} on another order.").format(label))

	if claims_first_order and (
		not is_first_order(cart)
		or has_claimed_first_order(cart, first_order_discounts, for_update=for_update)
	):
		for discount_name in sorted(base_amounts.keys() & set(first_order_discounts)):
			label = labels[discount_name] or frappe.get_cached_value(
				"Commera Discount", discount_name, "title"
			)
			breach(_("{0} is for a first order only.").format(label))

	for code in sorted(code for _discount, code in amounts if code):
		is_generated, times_used = frappe.db.get_value(
			"Commera Discount Code", code, ["is_generated", "times_used"], for_update=for_update
		)
		used = cint(times_used) - get_earlier_usage({"code": code}, earlier_orders)[0]
		if is_generated and (used > 0 or get_holds(cart, {"code": code}, for_update=for_update)):
			breach(_("{0} is a single-use code and another order has used it.").format(code))
	return breaches


def get_earlier_usage(filters: dict, earlier_orders: list[str]) -> tuple[int, float]:
	if not earlier_orders:
		return 0, 0.0
	use = frappe.qb.DocType("Commera Discount Use")
	query = (
		frappe.qb.from_(use)
		.select(Count(use.name), Sum(use.base_amount))
		.where(use.sales_order.isin(earlier_orders))
	)
	for field, value in filters.items():
		query = query.where(use[field] == value)
	count, amount = query.run()[0]
	return cint(count), flt(amount)


@latest_committed_reads()
def add_usage(base_amounts: dict[str, float], codes: set[str], base_order_total: float):
	# Increments, not recounts: the update reads the latest committed counter, whatever this snapshot holds.
	discount = frappe.qb.DocType("Commera Discount")
	for name, base_amount in base_amounts.items():
		(
			frappe.qb.update(discount)
			.set(discount.times_used, discount.times_used + 1)
			.set(discount.discount_given, discount.discount_given + base_amount)
			.set(discount.sales, discount.sales + base_order_total)
			.where(discount.name == name)
		).run()
		frappe.clear_document_cache("Commera Discount", name)
	code_table = frappe.qb.DocType("Commera Discount Code")
	for code in codes:
		(
			frappe.qb.update(code_table)
			.set(code_table.times_used, code_table.times_used + 1)
			.where(code_table.name == code)
		).run()
		frappe.clear_document_cache("Commera Discount Code", code)
