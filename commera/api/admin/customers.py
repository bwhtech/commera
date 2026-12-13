# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from collections import Counter

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Max, Sum
from frappe.utils.data import add_days, cint, cstr, date_diff, flt, formatdate, getdate
from pypika.enums import Equality
from pypika.terms import BasicCriterion, BetweenCriterion, ValueWrapper

from commera.b2b.settings import is_b2b_enabled
from commera.api.admin.analytics import (
	build_month_buckets,
	month_key,
	month_window,
)
from commera.api.admin.customer_payments import (
	build_order_count_term,
	build_paid_order_count_term,
	build_refunded_order_count_term,
	build_spent_term,
	read_customer_payments,
)
from commera.api.admin.customer_products import get_most_bought
from commera.api.admin.orders import (
	describe_payment_state,
	describe_state,
	get_list_order_by,
	is_webshop_order,
	parse_list_conditions,
	read_order_lifecycles,
	read_paid_orders,
)

PAGE_LENGTH = 20

SPEND_CHART_MONTHS = 12

ADDRESS_LINE_FIELDS = (
	"address_line1",
	"address_line2",
	"city",
	"state",
	"pincode",
	"country",
)

# Caps the IN lists the batched address/order reads build from a page.
MAX_PAGE_LENGTH = 100

# How many of a customer's newest orders the profile shows; "View all" opens the rest on the Orders list.
CUSTOMER_ORDER_LIMIT = 5


# The columns the merchant can sort the list by, and the select-list fields behind them.
CUSTOMER_SORT_FIELDS = {
	"name": "customer_name",
	"orders": "order_count",
	"spent": "spent",
	"since": "creation",
	"last_order": "last_order",
}

CUSTOMER_TABS = ("all", "repeat", "no_orders", "b2b", "b2b_pending")

# The tabs that carry their size: the ones that ask the merchant to act.
COUNTED_TABS = ("no_orders",)

# What the Filter control on the Customers screen may narrow by.
CUSTOMER_FILTER_FIELDS = ("city", "orders", "spent", "creation")

# A paid order is one whose payments, less refunds, come to more than nothing.
REPEAT_PAID_ORDERS = 2

# Built as criteria: a subquery's == is Python equality and its [] is LIMIT, never SQL.
NUMBER_COMPARISONS = {
	"=": Equality.eq,
	"!=": Equality.ne,
	"<": Equality.lt,
	">": Equality.gt,
	"<=": Equality.lte,
	">=": Equality.gte,
}


@frappe.whitelist()
@frappe.read_only()
def get_customers(
	search: str | None = None,
	tab: str = "all",
	sort_by: str = "since",
	sort_order: str = "desc",
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	conditions: list | str | None = None,
):
	"""The whole Customers screen in one call."""
	frappe.has_permission("Customer", ptype="read", throw=True)
	order_by = get_list_order_by(CUSTOMER_SORT_FIELDS, sort_by, sort_order)
	narrowing = get_customer_conditions(conditions)
	filters = [*narrowing, *get_customer_tab_filters(tab)]
	or_filters = get_customer_search_filters(search)

	customer = frappe.qb.DocType("Customer")
	customers = frappe.get_list(
		"Customer",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"name",
			"customer_name",
			"customer_type",
			"custom_b2b_status",
			"email_id",
			"creation",
			build_order_count_term(customer.name).as_("order_count"),
			build_spent_term(customer.name).as_("spent"),
			build_refunded_order_count_term(customer.name).as_("refunded_order_count"),
			build_last_order_term(customer.name).as_("last_order"),
		],
		order_by=order_by,
		start=cint(start),
		page_length=min(cint(page_length) or PAGE_LENGTH, MAX_PAGE_LENGTH),
	)
	addresses = read_customer_addresses([row.name for row in customers])
	buyer_emails = _read_b2b_buyer_emails([row.name for row in customers if not row.email_id and row.get("custom_b2b_status")])
	due_amounts = _read_b2b_due_amounts(
		[row.name for row in customers if row.get("custom_b2b_status") and cint(row.order_count) > 0]
	)

	counted_tabs = (*COUNTED_TABS, "b2b", "b2b_pending") if is_b2b_enabled() else COUNTED_TABS
	return {
		"customers": [
			get_customer_row(
				row, addresses.get(row.name, {}), buyer_emails.get(row.name), due_amounts.get(row.name, 0.0)
			)
			for row in customers
		],
		"total": count_customers(filters, or_filters),
		"tab_counts": {
			counted: count_customers([*narrowing, *get_customer_tab_filters(counted)], or_filters)
			for counted in counted_tabs
		},
	}


def _read_b2b_buyer_emails(customer_names: list[str]) -> dict[str, str]:
	if not customer_names:
		return {}
	portal_rows = frappe.get_all(
		"Portal User",
		filters={"parent": ("in", customer_names), "parenttype": "Customer"},
		fields=["parent", "user"],
		order_by="idx asc",
	)
	users = list({row.user for row in portal_rows if row.user})
	if not users:
		return {}
	emails_by_user = {
		row.name: row.email
		for row in frappe.get_all("User", filters={"name": ("in", users)}, fields=["name", "email"])
		if row.email and "@" in row.email
	}
	result = {}
	for row in portal_rows:
		if row.parent not in result and (email := emails_by_user.get(row.user)):
			result[row.parent] = email
	return result


def _read_b2b_due_amounts(customer_names: list[str]) -> dict[str, float]:
	if not customer_names:
		return {}
	orders = frappe.get_all(
		"Sales Order",
		filters={
			"customer": ("in", customer_names),
			"order_type": "Shopping Cart",
			"custom_ecommerce_payment_mode": "Invoice",
			"docstatus": 1,
		},
		fields=["name", "customer", "base_grand_total"],
	)
	if not orders:
		return {}
	paid = read_paid_orders([row.name for row in orders])
	totals: dict[str, float] = {}
	for row in orders:
		received = flt(paid.get(row.name, {}).get("base_received"))
		unpaid = max(flt(row.base_grand_total) - received, 0.0)
		if unpaid > 0:
			totals[row.customer] = flt(totals.get(row.customer, 0.0) + unpaid)
	return totals


def get_customer_row(
	row, address: dict, fallback_email: str | None = None, due_amount: float = 0.0
) -> dict:
	return {
		"id": row.name,
		"name": row.customer_name or row.name,
		"customer_type": row.get("customer_type") or "Individual",
		"b2b_status": cstr(row.get("custom_b2b_status")),
		"email": row.email_id or fallback_email,
		"city": address.get("city"),
		"orders": cint(row.order_count),
		"spent": flt(row.spent),
		"due_amount": flt(due_amount),
		"refunded_orders": cint(row.refunded_order_count),
		"since": row.creation,
		"last_order": row.last_order,
	}


def build_last_order_term(customer):
	"""The date of a customer's latest webshop order, as a subquery on `customer`."""
	sales_order = frappe.qb.DocType("Sales Order")
	return (
		frappe.qb.from_(sales_order)
		.select(Max(sales_order.transaction_date))
		.where(is_webshop_order(sales_order))
		.where(sales_order.customer == customer)
	)


def count_customers(filters: list, or_filters: list | None) -> int:
	# frappe.db.count takes no or_filters, so the matches are counted by their names.
	return len(frappe.get_list("Customer", filters=filters, or_filters=or_filters, pluck="name"))


def get_customer_search_filters(search: str | None) -> list | None:
	if not search:
		return None
	return [[fieldname, "like", f"%{search}%"] for fieldname in ("name", "customer_name", "email_id")]


def get_customer_tab_filters(tab: str) -> list:
	"""Repeat is two or more paid orders; No orders yet is no webshop order at all."""
	if tab not in CUSTOMER_TABS:
		frappe.throw(_("Unknown customer tab {0}.").format(tab))
	# Criteria, not ["name", "in", subquery]: get_list never returns on an `in` against a subquery.
	customer = frappe.qb.DocType("Customer")
	if tab == "repeat":
		return [compare_number(build_paid_order_count_term(customer.name), ">=", REPEAT_PAID_ORDERS)]
	if tab == "no_orders":
		return [compare_number(build_order_count_term(customer.name), "=", 0)]
	if tab == "b2b":
		return [["custom_b2b_status", "in", ["Approved", "Pending", "Rejected"]]]
	if tab == "b2b_pending":
		return [["custom_b2b_status", "=", "Pending"]]
	return []


def get_customer_conditions(conditions: list | str | None) -> list:
	"""The Filter control's rows as list filters; Orders and Spent compare their computed figures."""
	return [
		build_customer_condition(fieldname, operator_name, value)
		for fieldname, operator_name, value in parse_list_conditions(conditions, CUSTOMER_FILTER_FIELDS)
	]


def build_customer_condition(fieldname: str, operator_name: str, value):
	customer = frappe.qb.DocType("Customer")
	if fieldname == "creation":
		return build_since_condition(operator_name, value)
	if fieldname == "city" and operator_name == "is":
		# A customer without an address has no city either, so "not set" is "not among those with one".
		with_city = build_city_customers_query("is", "set")
		return customer.name.isin(with_city) if value == "set" else customer.name.notin(with_city)
	if fieldname == "city":
		return customer.name.isin(build_city_customers_query(operator_name, value))
	term = build_order_count_term(customer.name) if fieldname == "orders" else build_spent_term(customer.name)
	return compare_number(term, operator_name, value)


def build_since_condition(operator_name: str, value):
	"""Customer since is a date over a datetime column: a day runs from its midnight to the next one."""
	if operator_name not in ("=", "!=", ">", "<="):
		return ["creation", operator_name, value]
	creation = frappe.qb.DocType("Customer").creation
	day, next_day = getdate(value), add_days(getdate(value), 1)
	on_the_day = (creation >= day) & (creation < next_day)
	return {"=": on_the_day, "!=": on_the_day.negate(), ">": creation >= next_day, "<=": creation < next_day}[
		operator_name
	]


def build_city_customers_query(operator_name: str, value):
	"""The customers with an address whose city matches, as a subquery of names."""
	addresses = frappe.qb.get_query("Address", fields=["name"], filters=[["city", operator_name, value]])
	link = frappe.qb.DocType("Dynamic Link")
	return (
		frappe.qb.from_(link)
		.select(link.link_name)
		.where(link.parenttype == "Address")
		.where(link.link_doctype == "Customer")
		.where(link.parent.isin(addresses))
	)


def compare_number(term, operator_name: str, value):
	if operator_name in NUMBER_COMPARISONS:
		return BasicCriterion(NUMBER_COMPARISONS[operator_name], term, ValueWrapper(flt(value)))
	if operator_name == "between":
		low, high = (flt(bound) for bound in frappe.parse_json(value))
		return BetweenCriterion(term, ValueWrapper(low), ValueWrapper(high))
	if operator_name in ("in", "not in"):
		values = [flt(item) for item in (value or [])]
		return term.isin(values) if operator_name == "in" else term.notin(values)
	if operator_name in ("like", "not like"):
		return term.like(value) if operator_name == "like" else term.not_like(value)
	if operator_name == "is":
		# A count or a sum is never empty: "set" reads as more than nothing.
		return compare_number(term, "!=" if value == "set" else "=", 0)
	frappe.throw(_("Cannot filter by {0}.").format(operator_name))


def read_customer_addresses(customer_names: list) -> dict:
	if not customer_names:
		return {}

	address_names_by_customer: dict = {}
	for row in frappe.get_all(
		"Dynamic Link",
		filters={"parenttype": "Address", "link_doctype": "Customer", "link_name": ["in", customer_names]},
		fields=["parent", "link_name"],
	):
		address_names_by_customer.setdefault(row.link_name, []).append(row.parent)

	address_names = [name for names in address_names_by_customer.values() for name in names]
	if not address_names:
		return {}

	address_by_name = {
		row.name: row
		for row in frappe.get_all(
			"Address",
			filters={"name": ["in", address_names]},
			fields=["name", "is_primary_address", *ADDRESS_LINE_FIELDS],
		)
	}

	addresses = {}
	for customer, names in address_names_by_customer.items():
		rows = [address_by_name[name] for name in names if name in address_by_name]
		rows.sort(key=lambda row: not cint(row.is_primary_address))
		if not rows:
			continue
		addresses[customer] = {
			"city": next((row.city for row in rows if row.city), None),
			"address": format_address(rows[0]),
		}
	return addresses


def format_address(address) -> str | None:
	"""The street lines, then "City, State PIN" on one line, then the country; missing parts are left out."""
	part = {fieldname: cstr(address.get(fieldname)).strip() for fieldname in ADDRESS_LINE_FIELDS}
	place = ", ".join(value for value in (part["city"], part["state"]) if value)
	locality = " ".join(value for value in (place, part["pincode"]) if value)
	lines = (part["address_line1"], part["address_line2"], locality, part["country"])
	return "\n".join(line for line in lines if line) or None


@frappe.whitelist()
def get_customer(customer: str):
	"""Everything one customer's profile screen needs, in one call."""
	frappe.has_permission("Customer", doc=customer, ptype="read", throw=True)

	doc = frappe.db.get_value(
		"Customer",
		customer,
		[
			"name",
			"customer_name",
			"email_id",
			"mobile_no",
			"creation",
			"customer_details",
			"_user_tags",
			"custom_b2b_status",
		],
		as_dict=True,
	)
	if not doc:
		frappe.throw(_("Customer {0} not found").format(customer))

	webshop_orders = read_customer_webshop_orders(customer)
	lifetime_orders = [row for row in webshop_orders if cint(row.docstatus) < 2]
	first_order = lifetime_orders[0] if lifetime_orders else None
	last_order = lifetime_orders[-1] if lifetime_orders else None

	spending = get_customer_spending(customer, lifetime_orders)
	paid_order_names = set(spending.pop("paid_order_names"))
	# How they pay is read off paid orders only: an order that never paid says nothing about it.
	payment_modes = Counter(
		row.custom_ecommerce_payment_mode
		for row in lifetime_orders
		if row.custom_ecommerce_payment_mode and cstr(row.name) in paid_order_names
	)
	address = read_customer_addresses([doc.name]).get(doc.name, {})
	discount_uses = read_customer_discount_uses(customer)
	email = doc.email_id if (doc.email_id and "@" in cstr(doc.email_id)) else None
	if not email and doc.custom_b2b_status:
		email = _read_b2b_buyer_emails([doc.name]).get(doc.name)

	return {
		"id": doc.name,
		"name": doc.customer_name or doc.name,
		"b2b_status": cstr(doc.custom_b2b_status),
		"email": email,
		"phone": doc.mobile_no,
		"city": address.get("city"),
		"address": address.get("address"),
		"since": doc.creation,
		"orders": len(lifetime_orders),
		"cancelled_orders": len(webshop_orders) - len(lifetime_orders),
		**spending,
		"first_order": first_order.transaction_date if first_order else None,
		"last_order": last_order.transaction_date if last_order else None,
		"days_between_orders": get_days_between_orders(lifetime_orders),
		"payment_mode": payment_modes.most_common(1)[0][0] if payment_modes else None,
		"acquisition": get_acquisition(first_order.name if first_order else None),
		**get_most_bought(list(paid_order_names)),
		"note": cstr(doc.customer_details),
		"tags": [tag for tag in cstr(doc._user_tags).split(",") if tag],
		"discount_uses": discount_uses,
		"discount_saved": sum(flt(use.amount) for use in discount_uses),
		"recent_orders": read_customer_orders(webshop_orders),
	}


@frappe.whitelist(methods=["POST"])
def save_customer_note(customer: str, note: str):
	frappe.has_permission("Customer", doc=customer, ptype="write", throw=True)

	doc = frappe.get_doc("Customer", cstr(customer))
	doc.customer_details = cstr(note)
	doc.save()
	return doc.customer_details


def read_customer_webshop_orders(customer: str) -> list:
	"""Every webshop order the customer placed, cancelled ones too, oldest first."""
	sales_order = frappe.qb.DocType("Sales Order")
	return (
		frappe.qb.from_(sales_order)
		.select(
			sales_order.name,
			sales_order.transaction_date,
			sales_order.creation,
			sales_order.status,
			sales_order.grand_total,
			sales_order.base_grand_total,
			sales_order.currency,
			sales_order.docstatus,
			sales_order.per_delivered,
			sales_order.custom_ecommerce_payment_mode,
		)
		.where(sales_order.order_type == "Shopping Cart")
		.where(sales_order.customer == customer)
		.orderby(sales_order.transaction_date)
		.orderby(sales_order.creation)
	).run(as_dict=True)


def get_days_between_orders(lifetime_orders: list) -> int | None:
	"""Two orders are one gap, not a rhythm, so the cadence waits for a third."""
	if len(lifetime_orders) < 3:
		return None
	span = date_diff(lifetime_orders[-1].transaction_date, lifetime_orders[0].transaction_date)
	return cint(span / (len(lifetime_orders) - 1))


def get_customer_spending(customer: str, lifetime_orders: list) -> dict:
	"""Spent is money received less refunds. Paid, refunded, cash on delivery and payment pending orders
	add up to the order count; the average is per paid order, None without one."""
	payments = read_customer_payments(customer)
	spent = sum(flt(row.amount) for row in payments)
	totals = read_paid_orders([row.name for row in lifetime_orders])
	paid = [name for name, order in totals.items() if order.base_received > order.base_refunded]
	not_charged = [row for row in lifetime_orders if cstr(row.name) not in totals]
	cash_on_delivery = sum(1 for row in not_charged if row.custom_ecommerce_payment_mode == "COD")
	invoice_rows = [row for row in not_charged if row.custom_ecommerce_payment_mode == "Invoice"]
	payment_due_amount = sum(flt(row.base_grand_total) for row in invoice_rows)
	return {
		"spent": spent,
		"paid_order_names": paid,
		"paid_orders": len(paid),
		"refunded_orders": len(totals) - len(paid),
		"cash_on_delivery_orders": cash_on_delivery,
		"invoice_orders": len(invoice_rows),
		"payment_due_amount": flt(payment_due_amount),
		"payment_pending_orders": len(not_charged) - cash_on_delivery - len(invoice_rows),
		"average_order": flt(spent / len(paid)) if paid else None,
		"spent_by_month": get_spent_by_month(payments),
	}


def get_spent_by_month(payments: list) -> list:
	start, today, _months = month_window(SPEND_CHART_MONTHS)
	spent_by_key = dict.fromkeys(build_month_buckets(start, today), 0.0)

	for row in payments:
		key = month_key(row.posting_date)
		if key in spent_by_key:
			spent_by_key[key] += flt(row.amount)

	return [
		{"label": formatdate(f"{key}-01", "MMM"), "spent": spent_by_key[key]} for key in sorted(spent_by_key)
	]


def get_acquisition(first_order: str | None) -> dict | None:
	if not first_order:
		return None

	event = frappe.get_all(
		"Storefront Analytics Event",
		filters={"order_id": first_order},
		fields=["utm_source", "utm_campaign"],
		order_by="creation asc",
		limit=1,
	)
	if not event or not event[0].utm_source:
		return None
	return {"source": event[0].utm_source, "campaign": event[0].utm_campaign or None}


def read_customer_discount_uses(customer: str) -> list:
	use = frappe.qb.DocType("Commera Discount Use")
	discount = frappe.qb.DocType("Commera Discount")
	return (
		frappe.qb.from_(use)
		.left_join(discount)
		.on(discount.name == use.discount)
		.select(
			use.sales_order,
			use.code,
			use.base_amount.as_("amount"),
			use.creation.as_("used_on"),
			discount.title,
		)
		.where(use.customer == customer)
		.orderby(use.creation, order=Order.desc)
	).run(as_dict=True)


def read_customer_orders(webshop_orders: list) -> list:
	"""The newest of the customer's orders, cancelled ones included, as orders.get_orders words its rows."""
	orders = sorted(webshop_orders, key=lambda row: row.creation, reverse=True)[:CUSTOMER_ORDER_LIMIT]
	if not orders:
		return []

	order_names = [row.name for row in orders]
	sales_order_item = frappe.qb.DocType("Sales Order Item")
	item_counts = {
		row.parent: flt(row.total_qty)
		for row in (
			frappe.qb.from_(sales_order_item)
			.select(sales_order_item.parent, Sum(sales_order_item.qty).as_("total_qty"))
			.where(sales_order_item.parent.isin(order_names))
			.groupby(sales_order_item.parent)
			.run(as_dict=True)
		)
	}

	lifecycles = read_order_lifecycles(order_names)
	paid_orders = read_paid_orders(order_names)

	rows = []
	for row in orders:
		payment_state = describe_payment_state(row, paid_orders)
		rows.append(
			{
				"name": row.name,
				"placed_on": row.transaction_date,
				"status": row.status,
				"state": describe_state(row, lifecycles.get(cstr(row.name)), payment_state),
				"payment_state": payment_state,
				"total": flt(row.grand_total),
				"currency": row.currency,
				"item_count": item_counts.get(row.name, 0),
			}
		)
	return rows
