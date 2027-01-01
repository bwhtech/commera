# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from collections import Counter

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Count, Max
from frappe.utils.data import add_days, cint, cstr, date_diff, flt, formatdate, getdate
from pypika.enums import Equality
from pypika.terms import BasicCriterion, BetweenCriterion, ExistsCriterion, Field, PseudoColumn, ValueWrapper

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
	get_permitted_payment_names,
	read_customer_payment_metrics_batch,
	read_customer_payments,
)
from commera.api.admin.customer_products import get_most_bought
from commera.api.admin.orders import (
	describe_payment_state,
	describe_state,
	read_order_lifecycles,
	read_paid_orders,
)
from commera.b2b.settings import is_b2b_enabled
from commera.orders.digital import pick_digital_names
from commera.orders.packages import payable_total
from commera.orders.payments import describe_payment_method
from commera.orders.queries import get_permitted_orders_query, is_webshop_order
from commera.platform.list_query import get_list_order_by, parse_list_conditions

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
COUNTED_TABS = ("no_orders", "b2b_pending")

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
	can_read_orders = frappe.has_permission("Sales Order", ptype="read")
	can_read_payments = frappe.has_permission("Payment Entry", ptype="read")
	can_read_payments = can_read_orders and can_read_payments
	can_read_addresses = frappe.has_permission("Address", ptype="read")
	unavailable = set()
	if not is_b2b_enabled():
		unavailable.update(("b2b", "b2b_pending"))
	if not can_read_orders:
		unavailable.update(("orders", "last_order", "no_orders"))
	if not can_read_payments:
		unavailable.update(("spent", "repeat"))
	if not can_read_addresses:
		unavailable.add("city")

	sort_fields = {key: value for key, value in CUSTOMER_SORT_FIELDS.items() if key not in unavailable}
	filter_fields = [key for key in CUSTOMER_FILTER_FIELDS if key not in unavailable]
	tabs = [key for key in CUSTOMER_TABS if key not in unavailable]
	effective_sort_by = "since" if sort_by in unavailable else sort_by
	order_by = get_list_order_by(sort_fields, effective_sort_by, sort_order)
	effective_tab = "all" if tab in unavailable else tab
	narrowing = get_customer_conditions(conditions, unavailable)
	filters = [*narrowing, *get_customer_tab_filters(effective_tab)]
	or_filters = get_customer_search_filters(search)

	customer = frappe.qb.DocType("Customer")
	fields = ["name", "customer_name", "email_id", "creation"]
	if "b2b" in tabs:
		fields.extend(["commera_b2b_status", "commera_b2b_company_name"])
	# Correlated order/payment subqueries only belong in SELECT when ORDER BY sorts on them; otherwise batch on the page.
	select_order_count = can_read_orders and effective_sort_by == "orders"
	select_last_order = can_read_orders and effective_sort_by == "last_order"
	select_spent = can_read_payments and effective_sort_by == "spent"
	if select_order_count:
		fields.append(build_order_count_term(customer.name).as_("order_count"))
	if select_last_order:
		fields.append(build_last_order_term(customer.name).as_("last_order"))
	if select_spent:
		fields.append(build_spent_term(customer.name).as_("spent"))

	# Frappe 16 refuses an order_by that names a subquery's alias, so such a sort joins the query afterwards.
	sorts_on_subquery = select_order_count or select_last_order or select_spent
	query = frappe.get_list(
		"Customer",
		filters=filters,
		or_filters=or_filters,
		fields=fields,
		order_by=None if sorts_on_subquery else order_by,
		start=cint(start),
		page_length=min(cint(page_length) or PAGE_LENGTH, MAX_PAGE_LENGTH),
		run=False,
	)
	if sorts_on_subquery:
		direction = Order.asc if sort_order == "asc" else Order.desc
		sort_col = sort_fields[effective_sort_by]
		if effective_sort_by == "last_order":
			# Always place customers without orders last on both MariaDB and Postgres.
			if frappe.db.db_type == "postgres":
				order_dir = "ASC" if direction == Order.asc else "DESC"
				query = query.orderby(PseudoColumn(f'"{sort_col}" {order_dir} NULLS LAST'))
			else:
				query = query.orderby(Field(sort_col).isnull()).orderby(Field(sort_col), order=direction)
		else:
			query = query.orderby(Field(sort_col), order=direction)
		query = query.orderby(customer.creation, order=direction)
	customers = query.run(as_dict=True)
	customer_names = [row.name for row in customers]
	if customer_names and can_read_orders and (not select_order_count or not select_last_order):
		order_stats = read_customer_order_stats_batch(customer_names)
		for row in customers:
			count, last_order = order_stats.get(row.name, (0, None))
			if not select_order_count:
				row.order_count = count
			if not select_last_order:
				row.last_order = last_order
	if customer_names and can_read_payments:
		payment_metrics = read_customer_payment_metrics_batch(customer_names)
		for row in customers:
			spent, refunded = payment_metrics.get(row.name, (0.0, 0))
			if not select_spent:
				row.spent = spent
			row.refunded_order_count = refunded

	addresses = read_customer_addresses(customer_names) if can_read_addresses else {}
	tab_counts = {
		counted: count_customers([*narrowing, *get_customer_tab_filters(counted)], or_filters)
		for counted in COUNTED_TABS
		if counted in tabs
	}
	total = tab_counts[effective_tab] if effective_tab in tab_counts else count_customers(filters, or_filters)

	return {
		"customers": [get_customer_row(row, addresses.get(row.name, {})) for row in customers],
		"total": total,
		"tab_counts": tab_counts,
		"sort_fields": list(sort_fields),
		"filter_fields": filter_fields,
		"tabs": tabs,
	}


def get_customer_row(row, address: dict) -> dict:
	result = {
		"id": row.name,
		"name": row.customer_name or row.name,
		"email": row.email_id,
		"city": address.get("city"),
		"since": row.creation,
	}
	if "commera_b2b_status" in row:
		result["b2b_status"] = row.commera_b2b_status or ""
	if "commera_b2b_company_name" in row:
		result["company_name"] = row.commera_b2b_company_name or ""
	if "order_count" in row:
		result.update(orders=cint(row.order_count), last_order=row.last_order)
	if "spent" in row:
		result.update(spent=flt(row.spent), refunded_orders=cint(row.refunded_order_count))
	return result


def build_last_order_term(customer):
	"""The date of a customer's latest webshop order, as a subquery on `customer`."""
	sales_order = frappe.qb.DocType("Sales Order")
	return (
		get_permitted_orders_query([Max(sales_order.transaction_date)])
		.where(is_webshop_order(sales_order))
		.where(sales_order.customer == customer)
	)


def read_customer_order_stats_batch(customer_names: list[str]) -> dict[str, tuple[int, object]]:
	"""Batch `(order_count, last_order)` for one page of customers in a single GROUP BY query."""
	if not customer_names:
		return {}
	sales_order = frappe.qb.DocType("Sales Order")
	rows = (
		get_permitted_orders_query(
			[
				sales_order.customer,
				Count(sales_order.name).as_("order_count"),
				Max(sales_order.transaction_date).as_("last_order"),
			]
		)
		.where(is_webshop_order(sales_order))
		.where(sales_order.customer.isin(customer_names))
		.groupby(sales_order.customer)
		.run(as_dict=True)
	)
	return {row.customer: (cint(row.order_count), row.last_order) for row in rows}


def count_customers(filters: list, or_filters: list | None) -> int:
	return cint(
		frappe.qb.get_query(
			"Customer",
			fields=[Count("*")],
			filters=filters,
			or_filters=or_filters,
			ignore_permissions=False,
		).run()[0][0]
	)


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
	if tab == "b2b":
		return [["commera_b2b_status", "=", "Approved"]]
	if tab == "b2b_pending":
		return [["commera_b2b_status", "=", "Pending"]]
	if tab == "repeat":
		return [compare_number(build_paid_order_count_term(customer.name), ">=", REPEAT_PAID_ORDERS)]
	if tab == "no_orders":
		sales_order = frappe.qb.DocType("Sales Order")
		has_order = (
			get_permitted_orders_query([sales_order.name])
			.where(is_webshop_order(sales_order))
			.where(sales_order.customer == customer.name)
		)
		return [ExistsCriterion(has_order).negate()]
	return []


def get_customer_conditions(conditions: list | str | None, unavailable: set) -> list:
	"""The Filter control's rows as list filters; Orders and Spent compare their computed figures."""
	return [
		build_customer_condition(fieldname, operator_name, value)
		for fieldname, operator_name, value in parse_list_conditions(conditions, CUSTOMER_FILTER_FIELDS)
		if fieldname not in unavailable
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
	addresses = frappe.qb.get_query(
		"Address", fields=["name"], filters=[["city", operator_name, value]], ignore_permissions=False
	)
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

	address_fields = ["name", "is_primary_address", *ADDRESS_LINE_FIELDS]
	# Administrator has unrestricted access; skipping the Address query hook avoids an 80-role DocPerm scan.
	if frappe.session.user == "Administrator":
		address_rows = frappe.get_all(
			"Address", filters={"name": ["in", address_names]}, fields=address_fields
		)
	else:
		address_rows = frappe.qb.get_query(
			"Address",
			ignore_permissions=False,
			filters={"name": ["in", address_names]},
			fields=address_fields,
		).run(as_dict=True)
	address_by_name = {row.name: row for row in address_rows}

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
@frappe.read_only()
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
			"commera_b2b_status",
		],
		as_dict=True,
	)
	if not doc:
		frappe.throw(_("Customer {0} not found").format(customer))

	profile = {
		"id": doc.name,
		"name": doc.customer_name or doc.name,
		"email": doc.email_id,
		"phone": doc.mobile_no,
		"since": doc.creation,
		"note": cstr(doc.customer_details),
		"tags": [tag for tag in cstr(doc._user_tags).split(",") if tag],
		"b2b_status": doc.commera_b2b_status or "",
	}
	if frappe.has_permission("Address", ptype="read"):
		addresses = read_customer_addresses([doc.name])
		profile.update({"city": None, "address": None, **addresses.get(doc.name, {})})
	if not frappe.has_permission("Sales Order", ptype="read"):
		return profile

	webshop_orders = read_customer_webshop_orders(customer)
	lifetime_orders = [row for row in webshop_orders if cint(row.docstatus) < 2]
	first_order = lifetime_orders[0] if lifetime_orders else None
	last_order = lifetime_orders[-1] if lifetime_orders else None
	if last_order and not (doc.email_id or doc.mobile_no):
		profile["last_order_contact"] = {
			"order": last_order.name,
			"email": last_order.contact_email,
			"phone": last_order.contact_mobile or last_order.contact_phone,
		}
	can_read_payments = frappe.has_permission("Payment Entry", ptype="read")
	permitted_payments = get_permitted_payment_names() if can_read_payments else None
	paid_orders = (
		read_paid_orders(
			[row.name for row in webshop_orders], orders=webshop_orders, permitted_payments=permitted_payments
		)
		if can_read_payments
		else {}
	)

	profile.update(
		{
			"orders": len(lifetime_orders),
			"cancelled_orders": len(webshop_orders) - len(lifetime_orders),
			"first_order": first_order.transaction_date if first_order else None,
			"last_order": last_order.transaction_date if last_order else None,
			"days_between_orders": get_days_between_orders(lifetime_orders),
			"acquisition": get_acquisition(first_order.name if first_order else None),
			"recent_orders": read_customer_orders(webshop_orders, paid_orders if can_read_payments else None),
		}
	)
	if can_read_payments:
		profile.update(get_customer_spending(customer, lifetime_orders, paid_orders))
	if frappe.has_permission("Commera Discount Use", ptype="read"):
		discount_uses = read_customer_discount_uses(customer)
		profile.update(
			discount_uses=discount_uses, discount_saved=sum(flt(use.amount) for use in discount_uses)
		)
	return profile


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
		get_permitted_orders_query(
			[
				"name",
				"transaction_date",
				"contact_email",
				"contact_phone",
				"contact_mobile",
				"creation",
				"status",
				"grand_total",
				"rounded_total",
				"disable_rounded_total",
				"rounding_adjustment",
				"base_grand_total",
				"currency",
				"docstatus",
				"per_delivered",
				"total_qty",
				"custom_ecommerce_payment_mode",
				"custom_ecommerce_status",
				"commera_contains_gift_card",
				"commera_digital_only",
				"custom_is_store_pickup",
			]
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


def get_customer_spending(customer: str, lifetime_orders: list, paid_orders: dict) -> dict:
	"""Spent is money received less refunds. Paid, refunded, cash on delivery and payment pending orders
	add up to the order count; the average is per paid order, None without one."""
	payments = read_customer_payments(customer)
	spent = sum(flt(row.amount) for row in payments)
	totals = {row.name: paid_orders[row.name] for row in lifetime_orders if row.name in paid_orders}
	paid = [name for name, order in totals.items() if order.base_received > order.base_refunded]
	not_charged = [row for row in lifetime_orders if cstr(row.name) not in totals]
	cash_on_delivery = sum(1 for row in not_charged if row.custom_ecommerce_payment_mode == "COD")
	payment_modes = Counter(
		row.custom_ecommerce_payment_mode
		for row in lifetime_orders
		if row.custom_ecommerce_payment_mode and row.name in paid
	)
	return {
		"spent": spent,
		"payment_mode": (
			describe_payment_method(payment_modes.most_common(1)[0][0]) if payment_modes else None
		),
		**get_most_bought(paid),
		"partly_paid_orders": sum(
			describe_payment_state(row, paid_orders)["key"] == "partially_paid" for row in lifetime_orders
		),
		"paid_orders": len(paid),
		"refunded_orders": len(totals) - len(paid),
		"cash_on_delivery_orders": cash_on_delivery,
		"payment_pending_orders": len(not_charged) - cash_on_delivery,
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
	query = (
		frappe.qb.get_query(
			"Commera Discount Use",
			fields=[use.sales_order, use.code, use.base_amount.as_("amount"), use.creation.as_("used_on")],
			filters={"customer": customer},
			ignore_permissions=False,
		)
		.where(use.sales_order.isin(get_permitted_orders_query(["name"])))
		.orderby(use.creation, order=Order.desc)
	)
	if frappe.has_permission("Commera Discount", ptype="read"):
		discounts = frappe.qb.get_query(
			"Commera Discount", fields=["name", "title"], ignore_permissions=False
		)
		query = query.left_join(discounts).on(discounts.name == use.discount).select(discounts.title)
	return query.run(as_dict=True)


def read_customer_orders(webshop_orders: list, paid_orders: dict | None) -> list:
	"""The newest of the customer's orders, cancelled ones included, as orders.get_orders words its rows."""
	orders = sorted(webshop_orders, key=lambda row: row.creation, reverse=True)[:CUSTOMER_ORDER_LIMIT]
	if not orders:
		return []

	order_names = [row.name for row in orders]
	lifecycles = read_order_lifecycles(order_names, pick_digital_names(orders))

	rows = []
	for row in orders:
		payment_state = describe_payment_state(row, paid_orders) if paid_orders is not None else None
		rows.append(
			{
				"name": row.name,
				"placed_on": row.transaction_date,
				"status": row.status,
				"state": describe_state(row, lifecycles.get(cstr(row.name)), payment_state),
				"payment_state": payment_state,
				"remaining": (
					payable_total(row) - paid_orders[row.name].received
					if payment_state and payment_state["key"] == "partially_paid"
					else None
				),
				"total": payable_total(row),
				"currency": row.currency,
				"item_count": flt(row.total_qty),
			}
		)
	return rows
