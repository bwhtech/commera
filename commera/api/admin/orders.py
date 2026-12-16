# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import N_, _
from frappe.query_builder import Case, Order
from frappe.query_builder.functions import Coalesce, Count, Max, Min, Sum
from frappe.utils import get_fullname
from frappe.utils.data import add_days, cint, cstr, flt, formatdate, get_datetime, getdate, strip_html
from pypika.terms import Function

from commera import telemetry
from commera.api.admin.catalog import DEFAULT_OPTION_VALUE, get_unpublishable_options
from commera.api.admin.fulfilment import (
	attach_package_label_revisions,
	build_label_order_context,
	can_record_payment,
	log_fulfilment_event,
	payable_total,
	read_fulfilment_events,
	read_order_packages,
	read_order_payments_detail,
	read_orders_payments_batch,
)
from commera.api.admin.inventory import get_inventory
from commera.api.admin.plugins import query_deliveries
from commera.api.orders import (
	REFUND_ORDER_REMARK_PREFIX,
	get_receipt_settlement,
	read_refund_entries,
	read_refunds_by_request,
	refund_receipt_key,
)
from commera.api.shipping import get_order_charge_lines
from commera.compat import make_delivery_note
from commera.core import latest_committed_reads
from commera.discounts.allocations import get_allocations, get_discount_rows, get_order_discount_rows
from commera.doc_events.payment_entry import read_gateway_requests
from commera.notifications import get_invoice_print_format
from commera.utils import get_address_lines, get_item_images, get_lines_the_store_ships, get_store_currency

PAGE_LENGTH = 20

# Caps the IN lists the batched lifecycle reads build from a page.
MAX_PAGE_LENGTH = 100

OPEN_STATUSES = ("To Deliver and Bill", "To Deliver", "To Bill")

ORDER_FIELDS = (
	"name",
	"customer",
	"customer_name",
	"contact_email",
	"contact_phone",
	"contact_mobile",
	"transaction_date",
	"creation",
	"order_type",
	"status",
	"docstatus",
	"currency",
	"conversion_rate",
	"total",
	"net_total",
	"discount_amount",
	"total_taxes_and_charges",
	"grand_total",
	"rounded_total",
	"disable_rounded_total",
	"rounding_adjustment",
	"base_grand_total",
	"base_rounded_total",
	"shipping_rule",
	"per_delivered",
	"custom_ecommerce_payment_mode",
	"custom_ecommerce_status",
	"custom_delivery_option",
	"custom_discount_allocations",
	"custom_cart_attributes",
	"shipping_address",
	"shipping_address_name",
	"customer_address",
	"address_display",
	"company",
	"company_address",
	"modified",
)

# Priority order, read top-down: an order is described by the furthest rung it has reached.
STAGE_LABELS = {
	"cancelled": N_("Cancelled"),
	"returned": N_("Returned"),
	"delivered": N_("Delivered"),
	"shipped": N_("Shipped"),
	# Everything went out but no carrier reports on it: to the owner that is still "Shipped".
	"fulfilled": N_("Shipped"),
	"partly_fulfilled": N_("Partly shipped"),
	"packed": N_("Packed"),
	"delivery_note_drafted": N_("Packing"),
	"to_fulfil": N_("To ship"),
	# An unsubmitted order is waiting on the owner, which is what "Draft" failed to tell them.
	"confirmation_pending": N_("Confirmation pending"),
}

# Sequential timeline, unlike STAGE_LABELS above, which is a priority ordering.
STEP_SEQUENCE = (
	"confirmation_pending",
	"to_fulfil",
	"delivery_note_drafted",
	"packed",
	"shipped",
	"delivered",
)
STEP_POSITIONS = {key: index for index, key in enumerate(STEP_SEQUENCE)}

# Milestone wording, not badge wording; same keys as STAGE_LABELS.
# Shop owners don't know what a Delivery Note is, so the wording stays plain even where the key isn't.
STEP_LABELS = {
	"confirmation_pending": N_("To confirm"),
	"to_fulfil": N_("Confirmed"),
	"delivery_note_drafted": N_("Packing"),
	"packed": N_("Packed"),
	"shipped": N_("Shipped"),
	"delivered": N_("Delivered"),
	"cancelled": N_("Cancelled"),
	"returned": N_("Returned"),
}

# A passed node names what happened, not what the order was waiting for.
DONE_STEP_LABELS = {"confirmation_pending": N_("Placed")}

# Rungs that annotate the dispatch node instead of earning a node of their own.
QUANTITY_STAGES = {"partly_fulfilled": "shipped", "fulfilled": "shipped"}

# These END the path rather than sitting on it.
TERMINAL_STAGES = ("cancelled", "returned")

# Anything unlisted (Draft, Ready To Ship, Cancelled) has not physically moved.
SHIPMENT_STAGES = {
	"Delivered": "delivered",
	"RTO": "returned",
	"Pickup Scheduled": "shipped",
	"In Transit": "shipped",
	"Out For Delivery": "shipped",
	"Undelivered": "shipped",
	"Lost": "shipped",
}

# Rungs where the order no longer waits on the owner; `shipped` is here deliberately.
SETTLED_STAGES = frozenset({"cancelled", "returned", "delivered", "shipped"})

# How many rows each Home panel shows before it sends the owner to the full screen.
OVERVIEW_PANEL_LENGTH = 5
OVERVIEW_WINDOW_DAYS = 30


# The columns the merchant can sort the list by, and the Sales Order fields behind them.
ORDER_SORT_FIELDS = {"date": "transaction_date", "total": "grand_total", "customer": "customer_name"}

# The Orders screen's tabs besides All. Every order is in exactly one; see build_order_tab.
ORDER_TABS = ("to_ship", "unpaid", "shipped", "closed")

# What the Filter control on the Orders screen may narrow by.
ORDER_FILTER_FIELDS = ("transaction_date", "customer", "grand_total", "custom_ecommerce_payment_mode")
FILTER_OPERATORS = (
	"=",
	"!=",
	"like",
	"not like",
	"in",
	"not in",
	"<",
	">",
	"<=",
	">=",
	"between",
	"timespan",
	"is",
)


@frappe.whitelist()
@frappe.read_only()
def get_orders(
	status: str | None = None,
	search: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	sort_by: str = "date",
	sort_order: str = "desc",
	conditions: list | str | None = None,
	stage: str | None = None,
):
	"""The whole Orders screen in one call. `status` is one of ORDER_TABS, or empty for All."""
	frappe.has_permission("Sales Order", ptype="read", throw=True)
	order_by = get_list_order_by(ORDER_SORT_FIELDS, sort_by, sort_order)
	if status and status not in ORDER_TABS:
		frappe.throw(_("Unknown orders tab {0}.").format(status))

	filters = parse_list_conditions(conditions, ORDER_FILTER_FIELDS)

	or_filters = (
		[["name", "like", f"%{search}%"], ["customer_name", "like", f"%{search}%"]] if search else None
	)

	tab_counts = count_orders_by_tab(filters, or_filters)
	total = tab_counts.get(status) if status else sum(tab_counts.values())
	if status:
		filters.append(build_order_tab() == status)
	if status == "to_ship" and stage in ("confirm", "pack"):
		filters.append(["docstatus", "=", int(stage == "pack")])
		total = get_permitted_orders_query([Count("*")], filters=filters, or_filters=or_filters).run()[0][0]

	orders = frappe.get_list(
		"Sales Order",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"name",
			"customer",
			"customer_name",
			"transaction_date",
			"status",
			"grand_total",
			"rounded_total",
			"rounding_adjustment",
			"disable_rounded_total",
			"currency",
			"conversion_rate",
			"per_delivered",
			"docstatus",
			"custom_ecommerce_payment_mode",
		],
		order_by=order_by,
		start=cint(start),
		page_length=min(cint(page_length) or PAGE_LENGTH, MAX_PAGE_LENGTH),
	)
	if not orders:
		return {"orders": [], "total": total, "tab_counts": tab_counts}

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
	paid_orders = read_paid_orders(order_names, orders=orders)

	return {
		"orders": [
			get_order_row(row, lifecycles.get(cstr(row.name)), paid_orders, item_counts.get(row.name, 0))
			for row in orders
		],
		"total": total,
		"tab_counts": tab_counts,
	}


def count_orders_by_tab(filters: list, or_filters: list | None) -> dict:
	"""How many orders each tab holds under the screen's search and filters, in one query."""
	tab = build_order_tab()
	rows = (
		get_permitted_orders_query(
			[tab.as_("tab"), Count("*").as_("count")], filters=filters, or_filters=or_filters
		)
		.groupby(tab)
		.run(as_dict=True)
	)
	counts = dict.fromkeys(ORDER_TABS, 0)
	counts.update({row.tab: cint(row.count) for row in rows})
	return counts


def get_permitted_orders_query(fields: list, **kwargs):
	"""A Sales Order query narrowed to the rows the session user may read, User Permissions included."""
	return frappe.qb.get_query("Sales Order", fields=fields, ignore_permissions=False, **kwargs)


def build_order_tab():
	"""Each order's one tab, pick_stage in SQL: closed (cancelled, returned, delivered, closed), shipped (all
	out, not delivered), unpaid (no payment, not COD), else to_ship (incl. unconfirmed COD, part-shipped)."""
	sales_order = frappe.qb.DocType("Sales Order")
	part_shipped = (
		(sales_order.per_delivered > 0) & (sales_order.per_delivered < 100) & (sales_order.status != "Closed")
	)

	def carrier_says(stage):
		return sales_order.name.isin(get_orders_by_latest_shipment(stage))

	return (
		Case()
		.when(sales_order.docstatus == 2, "closed")
		.when(carrier_says("returned"), "closed")
		.when(~part_shipped & carrier_says("delivered"), "closed")
		.when(~part_shipped & carrier_says("shipped"), "shipped")
		.when(sales_order.name.isin(get_returned_orders()), "closed")
		.when((sales_order.status == "Completed") | (sales_order.per_delivered >= 100), "shipped")
		.when(sales_order.status == "Closed", "closed")
		.when(is_awaiting_payment(sales_order), "unpaid")
		.else_("to_ship")
	)


def is_awaiting_payment(sales_order):
	"""The SQL twin of describe_payment_state's "Payment pending"."""
	return (Coalesce(sales_order.custom_ecommerce_payment_mode, "") != "COD") & sales_order.name.notin(
		build_paid_orders_query()
	)


def get_list_order_by(sort_fields: dict, sort_by: str, sort_order: str) -> str:
	"""A sortable column and direction as an order_by; `creation` breaks ties so pages never overlap."""
	if sort_by not in sort_fields:
		frappe.throw(_("Cannot sort by {0}.").format(sort_by))
	direction = "asc" if sort_order == "asc" else "desc"
	return f"{sort_fields[sort_by]} {direction}, creation {direction}"


def parse_list_conditions(conditions: list | str | None, allowed_fields: tuple) -> list:
	"""The Filter control's `[field, operator, value]` rows, limited to the fields a screen offers."""
	rows = frappe.parse_json(conditions) if isinstance(conditions, str) else conditions or []
	parsed = []
	for row in rows:
		if not isinstance(row, list | tuple) or len(row) != 3:
			frappe.throw(_("Each filter needs a field, an operator and a value."))
		fieldname, operator, value = row
		# The Filter control sends LIKE and NOT LIKE in capitals.
		operator = cstr(operator).lower()
		if fieldname not in allowed_fields or operator not in FILTER_OPERATORS:
			frappe.throw(_("Cannot filter by {0}.").format(fieldname))
		parsed.append([fieldname, operator, value])
	return parsed


def get_order_row(order, lifecycle, paid_orders: dict, item_count: float) -> dict:
	"""One row of the Orders list."""
	lifecycle = lifecycle or frappe._dict()
	payment_state = describe_payment_state(order, paid_orders)
	return {
		"name": order.name,
		"customer": order.customer_name or order.customer,
		"placed_on": order.transaction_date,
		"status": order.status,
		"state": describe_state(order, lifecycle, payment_state),
		"payment_state": payment_state,
		"total": payable_total(order),
		"currency": order.currency,
		"item_count": item_count,
		"payment_mode": order.custom_ecommerce_payment_mode,
		"payment_method": describe_payment_method(order.custom_ecommerce_payment_mode),
		"deliveries": lifecycle.get("printable_delivery_notes") or [],
	}


def build_order_invoices_query():
	"""Submitted Sales Invoices joined to the Sales Order they were raised against, nothing selected yet.
	A payment's reference points at the invoice, never the order - so this walks Sales Invoice Item.sales_order."""
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	sales_invoice = frappe.qb.DocType("Sales Invoice")
	return (
		frappe.qb.from_(sales_invoice_item)
		.join(sales_invoice)
		.on(sales_invoice_item.parent == sales_invoice.name)
		.where(sales_invoice.docstatus == 1)
	)


def read_order_invoices(order_name: str | int) -> list:
	"""Submitted Sales Invoices for one order, newest first; credit notes excluded - the return mapper copies
	`sales_order` onto them too. `creation` is selected: Postgres rejects a DISTINCT ordered by a column it lacks."""
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	sales_invoice = frappe.qb.DocType("Sales Invoice")
	rows = (
		build_order_invoices_query()
		.select(sales_invoice.name, sales_invoice.creation)
		.distinct()
		.where(sales_invoice_item.sales_order == order_name)
		.where(sales_invoice.is_return == 0)
		.orderby(sales_invoice.creation, order=Order.desc)
	).run(as_dict=True)
	return [cstr(row.name) for row in rows]


def build_order_receipts_query():
	"""Submitted 'Receive' Payment Entries joined to the order behind their invoice, nothing selected yet.
	A payment's reference points at the invoice, never the order."""
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	sales_invoice = frappe.qb.DocType("Sales Invoice")
	payment_entry_reference = frappe.qb.DocType("Payment Entry Reference")
	payment_entry = frappe.qb.DocType("Payment Entry")
	return (
		build_order_invoices_query()
		.join(payment_entry_reference)
		.on(
			(payment_entry_reference.reference_doctype == "Sales Invoice")
			& (payment_entry_reference.reference_name == sales_invoice.name)
		)
		.join(payment_entry)
		.on(payment_entry_reference.parent == payment_entry.name)
		.where(payment_entry.docstatus == 1)
		.where(payment_entry.payment_type == "Receive")
		# A NULL in a NOT IN subquery makes the whole predicate NULL and drops every order.
		.where(sales_invoice_item.sales_order.notnull())
	)


def build_paid_orders_query():
	"""Every Sales Order with at least one received payment, as a subquery."""
	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	return build_order_receipts_query().select(sales_invoice_item.sales_order).distinct()


def read_paid_orders(
	order_names: list, orders: dict | list | None = None, *, permitted_payments=None
) -> dict:
	"""What each paid order on a page received and had refunded, in constant queries however long the page.
	Only an order that received money is a key, so `name in paid_orders` reads as "was paid"."""
	if not order_names:
		return {}
	allocated_by_order = read_orders_payments_batch(
		order_names, orders=orders, permitted_payments=permitted_payments
	)
	receipts = [
		payment["entry"]
		for allocated in allocated_by_order.values()
		if allocated.received > 0
		for payment in allocated.payments
	]
	refunds = read_refund_entries(receipts)
	permitted = read_permitted_refunds(refunds, permitted_payments)
	refund_orders = read_refund_orders(refunds)
	requests = read_gateway_requests(order_names) if receipts else ()
	requests_by_order = {}
	for request in requests:
		requests_by_order.setdefault(cstr(request.ref_docname), []).append(request)
	gateway_refunds = read_refunds_by_request(requests)
	paid_orders = {}
	for order_name in order_names:
		key = cstr(order_name)
		allocated = allocated_by_order.get(key)
		if not allocated or allocated.received <= 0:
			continue
		totals = frappe._dict(
			received=allocated.received,
			base_received=allocated.base_received,
			refunded=0.0,
			base_refunded=0.0,
			refunded_on=None,
			refunds=[],
		)
		groups = {}
		for payment in allocated.payments:
			groups.setdefault(refund_receipt_key(payment["entry"]), []).append(payment)
		for payments in groups.values():
			settled, _reserved, _limit, entries = get_receipt_settlement(
				payments[0]["entry"], refunds, requests_by_order.get(key, ()), gateway_refunds
			)
			# Refunds that name no order are shared by the orders the receipts paid for.
			receipts_total = sum(flt(payment["entry"].base_paid_amount) for payment in payments)
			share = (
				sum(payment["base_amount"] for payment in payments) / receipts_total if receipts_total else 0
			)
			gateway_amount = settled - sum(flt(entry.paid_amount) for entry in entries)
			totals.refunded += gateway_amount
			totals.base_refunded += gateway_amount * allocated.base_received / allocated.received
			for entry in entries:
				owner = refund_orders.get(entry.name)
				if (owner and owner != key) or (permitted is not None and entry.name not in permitted):
					continue
				ratio = 1 if owner else share
				amount = flt(entry.paid_amount) * ratio
				date = getdate(entry.posting_date)
				totals.refunded += amount
				totals.base_refunded += flt(entry.base_paid_amount) * ratio
				totals.refunded_on = max(date, totals.refunded_on or date)
				totals.refunds.append({"name": entry.name, "amount": amount, "date": date})
		totals.refunded = flt(totals.refunded, allocated.precision)
		paid_orders[key] = totals
	return paid_orders


def attach_refund_order(query, refund):
	order = frappe.qb.DocType("Sales Order").as_("refund_order")
	order_name = Function("SUBSTRING", refund.remarks, len(REFUND_ORDER_REMARK_PREFIX) + 1)
	return query.left_join(order).on(
		refund.remarks.like(f"{REFUND_ORDER_REMARK_PREFIX}%")
		& (order.name == order_name)
		& (order.customer == refund.party)
		& (order.company == refund.company)
	)


def read_permitted_refunds(refunds: dict, permitted_payments) -> set | None:
	"""Names of the refunds the user may read, or None when every refund counts."""
	if permitted_payments is None:
		return None
	return read_permitted_payments(
		[entry.name for entries in refunds.values() for entry in entries], permitted_payments
	)


def read_permitted_payments(names: list, permitted_payments) -> set:
	"""The names in `names` that `permitted_payments` holds; None holds no name."""
	if permitted_payments is None or not names:
		return set()
	payment_entry = frappe.qb.DocType("Payment Entry")
	return set(
		frappe.qb.from_(payment_entry)
		.select(payment_entry.name)
		.where(payment_entry.name.isin(names))
		.where(payment_entry.name.isin(permitted_payments))
		.run(pluck=True)
	)


def read_refund_orders(refunds: dict) -> dict:
	"""The order each refund names in its remarks, kept only when that order belongs to the refund's party."""
	entries = {
		entry.name: entry
		for group in refunds.values()
		for entry in group
		if cstr(entry.remarks).startswith(REFUND_ORDER_REMARK_PREFIX)
	}
	named = {name: cstr(entry.remarks)[len(REFUND_ORDER_REMARK_PREFIX) :] for name, entry in entries.items()}
	if not named:
		return {}
	orders = {
		row.name: row
		for row in frappe.get_all(
			"Sales Order",
			filters={"name": ["in", list(set(named.values()))]},
			fields=["name", "customer", "company"],
		)
	}
	return {
		name: order_name
		for name, order_name in named.items()
		if (order := orders.get(order_name))
		and order.customer == entries[name].party
		and order.company == entries[name].company
	}


def describe_payment_state(order, paid_orders: dict) -> dict:
	"""paid | cod | pending | not_charged | refunded | partially_refunded, the one payment wording for
	the list and the order. `paid_orders` comes from read_paid_orders."""
	totals = paid_orders.get(cstr(order.name))
	if not (totals and totals.received) and cint(order.docstatus) == 2:
		return {"key": "not_charged", "label": _("Not charged")}
	if not (totals and totals.received) and order.custom_ecommerce_payment_mode == "COD":
		return {"key": "cod", "label": _("Cash on delivery")}
	if not (totals and totals.received):
		return {"key": "pending", "label": _("Payment pending")}
	if totals.refunded >= totals.received:
		return {"key": "refunded", "label": _("Refunded")}
	if totals.refunded > 0:
		return {"key": "partially_refunded", "label": _("Partly refunded")}
	order_total = payable_total(order)
	if order_total > 0 and flt(totals.received) < order_total - 0.01:
		return {"key": "partially_paid", "label": _("Partly paid")}
	return {"key": "paid", "label": _("Paid")}


def describe_payment_method(payment_mode: str | None) -> str | None:
	"""The shopper's way of paying in the owner's words: COD is spelled out."""
	if payment_mode == "COD":
		return _("Cash on delivery")
	return _(payment_mode) if payment_mode else None


def get_returned_orders():
	"""The orders a submitted return has reversed, as a subquery. A return resets per_delivered, so
	these drift back into an open ERPNext status."""
	delivery_note = frappe.qb.DocType("Delivery Note")
	delivery_note_item = frappe.qb.DocType("Delivery Note Item")
	return (
		frappe.qb.from_(delivery_note_item)
		.join(delivery_note)
		.on(delivery_note_item.parent == delivery_note.name)
		.select(delivery_note_item.against_sales_order)
		.where(delivery_note.docstatus == 1)
		.where(delivery_note.is_return == 1)
		# A NULL anywhere in a NOT IN subquery makes the whole predicate NULL and drops every order.
		.where(delivery_note_item.against_sales_order.notnull())
		.where(delivery_note_item.against_sales_order != "")
	)


def get_orders_by_latest_shipment(stage: str):
	"""The orders whose newest shipment puts them on `stage`, as a subquery. Only the latest counts: a
	rebooked order carries a stale older request that must not decide its stage."""
	shipment = frappe.qb.DocType("Shipment")
	statuses = tuple(status for status, status_stage in SHIPMENT_STAGES.items() if status_stage == stage)
	newest_match = Max(
		Case().when(shipment.custom_shipment_status.isin(statuses), shipment.creation).else_(None)
	)
	return (
		frappe.qb.from_(shipment)
		.select(shipment.custom_sales_order)
		.where(shipment.docstatus < 2)
		.where(shipment.custom_sales_order.notnull())
		.groupby(shipment.custom_sales_order)
		.having(newest_match == Max(shipment.creation))
	)


def describe_state(order, lifecycle=None, payment_state: dict | None = None):
	"""Where this order sits on the fulfilment ladder: a stable key plus the owner-facing label. Pass
	`payment_state` to word an unpaid order as build_order_tab files it."""
	lifecycle = lifecycle or frappe._dict()
	key = pick_stage(order, lifecycle)
	# A confirmed order still waiting for its money sits in the Unpaid tab, so it is not "To ship".
	if key == "to_fulfil" and (payment_state or {}).get("key") == "pending":
		return {"key": "awaiting_payment", "label": _("On hold")}
	label = STAGE_LABELS.get(key)
	return {"key": key, "label": _(label) if label else cstr(order.status)}


def pick_stage(order, lifecycle) -> str:
	"""The furthest rung this order has reached, tried from the top of the ladder down."""
	if cint(order.docstatus) == 2:
		return "cancelled"
	stage_from_shipment = lifecycle.get("stage_from_shipment")
	if stage_from_shipment == "returned" or (stage_from_shipment and not is_part_shipped(order)):
		return stage_from_shipment
	if lifecycle.get("has_return"):
		return "returned"
	if order.status == "Completed" or flt(order.per_delivered) >= 100:
		if lifecycle.get("all_packages_delivered"):
			return "delivered"
		return "fulfilled"
	if flt(order.per_delivered) > 0:
		return "partly_fulfilled"
	# Below fulfilment: ERPNext refuses a Packing Slip against anything but a draft Delivery Note.
	if lifecycle.get("has_packing_slip"):
		return "packed"
	if lifecycle.get("has_draft_delivery_note"):
		return "delivery_note_drafted"
	if cint(order.docstatus) == 0:
		return "confirmation_pending"
	if order.status in OPEN_STATUSES:
		return "to_fulfil"
	# On Hold, Closed and friends keep ERPNext's own word rather than a rung they never reached.
	return cstr(order.status)


def is_part_shipped(order) -> bool:
	# A parcel carries only the units on its Delivery Note; closing the order is what settles the rest.
	return 0 < flt(order.per_delivered) < 100 and order.status != "Closed"


def describe_progress(order, lifecycle=None) -> list:
	"""The order's walk along the fulfilment path, as the nodes a stepper draws."""
	lifecycle = lifecycle or frappe._dict()
	stage = pick_stage(order, lifecycle)
	timestamps = read_step_timestamps(order, lifecycle)
	reached = furthest_step_reached(order, lifecycle)

	sequence = get_step_sequence(lifecycle)

	if stage in TERMINAL_STAGES:
		steps = [build_step(key, "done", timestamps) for key in sequence if STEP_POSITIONS[key] <= reached]
		steps.append(build_step(stage, "current", timestamps))
		return steps

	# A stage with no node of its own borrows the dispatch node, or falls back to the paperwork.
	current = STEP_POSITIONS.get(QUANTITY_STAGES.get(stage, stage), reached)
	has_own_words = stage not in STEP_POSITIONS and stage != "fulfilled"
	note = (STAGE_LABELS.get(stage) or cstr(order.status)) if has_own_words else None

	return [
		build_step(
			key,
			get_step_state(STEP_POSITIONS[key], current),
			timestamps,
			note=note if STEP_POSITIONS[key] == current else None,
		)
		for key in sequence
	]


def get_step_sequence(lifecycle) -> tuple:
	"""Packing is optional paperwork: without a Packing Slip nothing proves it happened, so the ladder
	does not draw a Packed node that would read as done with no date."""
	if lifecycle.get("has_packing_slip"):
		return STEP_SEQUENCE
	return tuple(key for key in STEP_SEQUENCE if key != "packed")


def get_step_state(position: int, current: int) -> str:
	if position < current:
		return "done"
	return "current" if position == current else "upcoming"


def build_step(key: str, state: str, timestamps: dict, note: str | None = None) -> dict:
	"""One node. `at` is only ever a date a document actually carries, never an inferred one."""
	label = DONE_STEP_LABELS.get(key, STEP_LABELS[key]) if state == "done" else STEP_LABELS[key]
	return {
		"key": key,
		"label": _(label),
		"state": state,
		"at": timestamps.get(key),
		"note": _(note) if note else None,
	}


def furthest_step_reached(order, lifecycle) -> int:
	"""How far along the sequence the paperwork proves this order got."""
	# A submitted order has cleared confirmation, so its walk starts a rung above a draft's.
	reached = 0 if cint(order.docstatus) == 0 else STEP_POSITIONS["to_fulfil"]
	if lifecycle.get("has_draft_delivery_note") or lifecycle.get("delivery_notes"):
		reached = STEP_POSITIONS["delivery_note_drafted"]
	if lifecycle.get("has_packing_slip"):
		reached = max(reached, STEP_POSITIONS["packed"])
	# A return proves the goods went out before they came back, and it is what reset per_delivered.
	if flt(order.per_delivered) > 0 or lifecycle.get("has_return") or lifecycle.get("dispatched_on"):
		reached = max(reached, STEP_POSITIONS["shipped"])
	if lifecycle.get("stage_from_shipment") in ("shipped", "delivered", "returned"):
		reached = max(reached, STEP_POSITIONS["shipped"])
	# RTO is a parcel that came back without ever arriving, so only an actual delivery scan counts.
	if lifecycle.get("stage_from_shipment") == "delivered" or lifecycle.get("all_packages_delivered"):
		reached = max(reached, STEP_POSITIONS["delivered"])
	return reached


def read_step_timestamps(order, lifecycle) -> dict:
	"""When each node happened, from the documents the lifecycle reader already fetched."""
	return {
		"confirmation_pending": order.get("creation"),
		# A draft carries an order date already, but nothing has been confirmed on it yet.
		"to_fulfil": get_event_time(order.transaction_date, order.get("creation"))
		if cint(order.docstatus)
		else None,
		"delivery_note_drafted": lifecycle.get("drafted_on"),
		"packed": lifecycle.get("packed_on"),
		"shipped": lifecycle.get("shipped_on") or lifecycle.get("dispatched_on"),
		"delivered": lifecycle.get("delivered_on"),
		# An RTO has no return document, so the carrier's word is the fallback, not the first choice.
		"returned": lifecycle.get("returned_on") or lifecycle.get("carrier_returned_on"),
		# Cancelling is the last thing that can be done to a Sales Order.
		# ponytail: modified stands in for a cancellation timestamp, revisit if a version log is read here
		"cancelled": order.get("modified") if cint(order.docstatus) == 2 else None,
	}


def get_event_time(at, created):
	"""A document's own date, never before the moment it was recorded that same day: otherwise a
	shipment posted at 10:00:00 sorts before the 10:00:01 draft it was made from."""
	if not at or not created:
		return at
	at, created = get_datetime(at), get_datetime(created)
	return max(at, created) if getdate(at) == getdate(created) else at


def keep_earliest(lifecycle, field: str, value) -> None:
	"""First of its kind wins: an order split across two delivery notes was drafted when the first
	one was, not when the last one was."""
	if not value:
		return
	current = lifecycle.get(field)
	if current is None or value < current:
		lifecycle[field] = value


def keep_latest(lifecycle, field: str, value) -> None:
	"""Last of its kind wins: an order returned in two parts came back when the last part did."""
	if not value:
		return
	current = lifecycle.get(field)
	if current is None or value > current:
		lifecycle[field] = value


def new_lifecycle():
	"""An order's blank lifecycle, so every reader can append to the lists without a guard."""
	return frappe._dict(delivery_notes=[], printable_delivery_notes=[])


def read_order_lifecycles(order_names: list) -> dict:
	"""Fulfilment paperwork behind a page of orders, keyed by `cstr(name)` - an autoincrement name is an int.
	`delivery_notes` is submitted notes; `printable_delivery_notes` adds drafts but never returns."""
	if not order_names:
		return {}

	lifecycles = {cstr(name): new_lifecycle() for name in order_names}

	delivery_note_links = frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": ["in", order_names], "docstatus": ["<", 2]},
		fields=["parent", "against_sales_order"],
	)
	orders_by_delivery_note = {}
	for row in delivery_note_links:
		orders_by_delivery_note.setdefault(cstr(row.parent), set()).add(cstr(row.against_sales_order))

	delivery_note_names = list(orders_by_delivery_note)
	if delivery_note_names:
		package_statuses_by_order: dict[str, list[str]] = {}
		for note in frappe.get_all(
			"Delivery Note",
			filters={"name": ["in", delivery_note_names]},
			fields=[
				"name",
				"docstatus",
				"is_return",
				"creation",
				"posting_date",
				"posting_time",
				"custom_fulfilment_status",
				"custom_delivered_at",
			],
		):
			# With its time, so the activity can tell a shipment from the preparing done that morning.
			posted_at = get_event_time(
				f"{note.posting_date} {note.posting_time or '00:00:00'}", note.creation
			)
			for order_name in orders_by_delivery_note.get(cstr(note.name), ()):
				lifecycle = lifecycles.setdefault(order_name, new_lifecycle())
				if cint(note.is_return) and not cint(note.docstatus):
					continue
				if not cint(note.is_return):
					lifecycle.printable_delivery_notes.append(cstr(note.name))
				if cint(note.docstatus) == 1:
					lifecycle.delivery_notes.append(cstr(note.name))
					if cint(note.is_return):
						lifecycle.has_return = True
						keep_latest(lifecycle, "returned_on", posted_at)
						continue
					keep_earliest(lifecycle, "dispatched_on", posted_at)
					package_statuses_by_order.setdefault(order_name, []).append(
						cstr(note.custom_fulfilment_status)
					)
					if cstr(note.custom_fulfilment_status) == "Delivered" and note.custom_delivered_at:
						keep_latest(lifecycle, "delivered_on", note.custom_delivered_at)
				else:
					lifecycle.has_draft_delivery_note = True
				# A return note never dates the drafting of the outbound one.
				keep_earliest(lifecycle, "drafted_on", note.creation)

		for order_name, statuses in package_statuses_by_order.items():
			if statuses and all(status == "Delivered" for status in statuses):
				lifecycles[order_name].all_packages_delivered = True

		for slip in frappe.get_all(
			"Packing Slip",
			filters={"delivery_note": ["in", delivery_note_names], "docstatus": ["<", 2]},
			fields=["delivery_note", "creation"],
		):
			for order_name in orders_by_delivery_note.get(cstr(slip.delivery_note), ()):
				lifecycles[order_name].has_packing_slip = True
				keep_earliest(lifecycles[order_name], "packed_on", slip.creation)

	read_shipment_stages(order_names, lifecycles)

	for lifecycle in lifecycles.values():
		lifecycle.delivery_notes = sorted(set(lifecycle.delivery_notes))
		lifecycle.printable_delivery_notes = sorted(set(lifecycle.printable_delivery_notes))
	return lifecycles


def read_shipment_stages(order_names: list, lifecycles: dict) -> None:
	"""Fold each order's latest carrier status into its lifecycle, in one read."""
	for shipment in frappe.get_all(
		"Shipment",
		filters={"custom_sales_order": ["in", order_names], "docstatus": ["<", 2]},
		fields=["custom_sales_order", "custom_shipment_status", "creation", "modified", "pickup_date"],
		order_by="creation desc",
	):
		lifecycle = lifecycles.get(cstr(shipment.custom_sales_order))
		if lifecycle is None or "stage_from_shipment" in lifecycle:
			continue
		stage = SHIPMENT_STAGES.get(cstr(shipment.custom_shipment_status))
		lifecycle.stage_from_shipment = stage
		if stage in ("shipped", "delivered", "returned"):
			# The carrier's pickup date wins over the booking date where the provider gave one.
			keep_earliest(lifecycle, "shipped_on", shipment.pickup_date or shipment.creation)
		if stage in ("delivered", "returned"):
			field = "delivered_on" if stage == "delivered" else "carrier_returned_on"
			keep_latest(lifecycle, field, shipment.modified)


def get_order_charges(order):
	charge_lines = get_order_charge_lines(order.name, order.shipping_rule)

	precision = frappe.get_precision("Sales Order", "grand_total", order.currency)
	shipping = flt(charge_lines["shipping"], precision)
	cod_charge = flt(charge_lines["cod_charge"], precision)
	plugin_fees = charge_lines["plugin_fees"]
	plugin_fee_total = flt(sum(fee["amount"] for fee in plugin_fees), precision)
	return {
		"shipping": shipping,
		"cod_charge": cod_charge,
		"plugin_fees": plugin_fees,
		"tax": flt(flt(order.total_taxes_and_charges) - shipping - cod_charge - plugin_fee_total, precision),
	}


def order_return_options(name, state):
	from commera.utils import can_return

	if state not in ("delivered", "returned") or not frappe.has_permission("Delivery Note", "read"):
		return {}
	rows = frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": name, "docstatus": ["<", 2]},
		fields=["item_code", "qty", "parent", "docstatus"],
	)
	notes = {row.parent for row in rows if row.qty < 0}
	visible = (
		frappe.get_list("Delivery Note", filters={"name": ["in", list(notes)]}, fields=["name", "docstatus"])
		if notes
		else []
	)
	period = frappe.get_cached_value("Commera Settings", "Commera Settings", "return_period")
	eligible = {}
	if period and frappe.has_permission("Delivery Note", "create") and can_return(name, period):
		# The return API addresses one SKU at a time. Multi-line SKUs need a specific note in Desk.
		excluded = {row.item_code for row in rows if row.qty < 0}
		for row in rows:
			if row.docstatus != 1 or row.qty <= 0:
				continue
			if row.item_code in eligible:
				excluded.add(row.item_code)
			eligible[row.item_code] = row.qty
		for code in excluded:
			eligible.pop(code, None)
	return {"eligible": eligible, "notes": visible}


@frappe.whitelist()
@frappe.read_only()
def get_order(sales_order: str):
	"""Everything one order's screen needs, in one call."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	# customer_payments.py imports this module, so the import stays local.
	from commera.api.admin.customer_payments import get_permitted_payment_names

	order = read_order(sales_order)
	lifecycle = order.lifecycle
	charges = get_order_charges(order)
	paid_orders = read_paid_orders([order.name], orders={cstr(order.name): order})
	payment = paid_orders.get(cstr(order.name)) or frappe._dict(received=0.0, refunded=0.0)
	payment_state = describe_payment_state(order, paid_orders)
	state = describe_state(order, lifecycle, payment_state)
	allocations = get_allocations(order)
	packages, unfulfilled_lines = read_order_packages(order.name, order.lines)
	# The totals stay whole, as Sales Order.advance_paid shows them; the entries need Payment Entry read.
	can_read_payments = frappe.has_permission("Payment Entry", ptype="read")
	permitted_payments = get_permitted_payment_names() if can_read_payments else None
	payments = (
		read_order_payments_detail(
			order.name,
			fallback_method=describe_payment_method(order.custom_ecommerce_payment_mode),
			permitted_payments=permitted_payments,
		)
		if can_read_payments
		else []
	)
	refunds = payment.get("refunds", [])
	permitted_refunds = read_permitted_payments([refund["name"] for refund in refunds], permitted_payments)
	refunds = sorted(
		(refund for refund in refunds if refund["name"] in permitted_refunds),
		key=lambda refund: refund["date"],
	)
	paid_amount = flt(payment.received)
	order_precision = frappe.get_precision("Sales Order", "grand_total", order.currency)
	phone = get_order_phone(order)
	shipping_address = get_shipping_address(order)
	company_name = frappe.db.get_single_value("Commera Settings", "store_name") or order.company
	company_address = get_company_ship_from_address(order)
	attach_package_label_revisions(
		packages,
		build_label_order_context(
			order,
			packages,
			unfulfilled_lines,
			paid_amount,
			company_name=company_name,
			company_address=company_address,
			shipping_address=shipping_address,
			phone=phone,
		),
	)
	fulfilment_events = read_fulfilment_events(
		order.name, order, payments, packages, can_read_payments=can_read_payments
	)

	return {
		"name": order.name,
		"customer": order.customer_name or order.customer,
		"customer_id": order.customer,
		"email": order.contact_email,
		"phone": phone,
		"placed_on": order.transaction_date,
		"placed_at": cstr(order.creation),
		"status": order.status,
		"state": state,
		"progress": describe_progress(order, lifecycle),
		"currency": order.currency,
		"total": flt(order.total),
		"net_total": flt(order.net_total),
		"shipping": charges["shipping"],
		"order_discounts": get_order_discount_rows(order),
		"shipping_discounts": get_discount_rows(allocations, ("Shipping",)),
		# The delivery option the shopper actually chose and paid for. Empty on an order placed
		# before the shipping connector was installed, or one that took the flat Shipping Rule.
		"delivery_option": order.custom_delivery_option,
		"cod_charge": charges["cod_charge"],
		"plugin_fees": charges["plugin_fees"],
		"tax": charges["tax"],
		"total_taxes_and_charges": flt(order.total_taxes_and_charges),
		"grand_total": flt(order.grand_total),
		"payable_total": payable_total(order),
		"rounding_adjustment": flt(payable_total(order) - order.grand_total, order_precision),
		"amount_due": max(0, flt(payable_total(order) - paid_amount, order_precision)),
		"is_cod": order.custom_ecommerce_payment_mode == "COD",
		"payment_mode": order.custom_ecommerce_payment_mode,
		"payment_method": describe_payment_method(order.custom_ecommerce_payment_mode),
		"payment_state": payment_state,
		"paid_amount": paid_amount,
		"can_record_payment": can_record_payment(order.name),
		"returns": order_return_options(order.name, state["key"]),
		"payments": payments,
		"refunded_amount": flt(payment.refunded),
		"refunded_on": refunds[-1]["date"] if refunds else None,
		"refunds": refunds,
		"shipping_address": shipping_address,
		"company_name": company_name,
		"company_address": company_address,
		"customer_summary": get_customer_summary(order.customer),
		"tags": order.tags,
		"can_fulfil": can_fulfil_order(order, state),
		"items": [
			{
				"so_detail": row.name,
				"item_code": row.item_code,
				"title": row.product_title or row.item_name,
				"item_name": row.item_name,
				"option": row.option,
				"size": row.size,
				"qty": flt(row.qty),
				"delivered_qty": flt(row.delivered_qty),
				"delivered_by_supplier": cint(row.delivered_by_supplier),
				"rate": flt(row.rate),
				"amount": flt(row.amount),
				"image": row.image,
				"discounts": get_discount_rows(allocations, line=row.idx),
			}
			for row in order.lines
		],
		"packages": packages,
		"unfulfilled_lines": unfulfilled_lines,
		"fulfilment_events": fulfilment_events,
		"deliveries": lifecycle.get("printable_delivery_notes") or [],
		"invoices": read_order_invoices(order.name),
		"invoice_print_format": get_invoice_print_format(),
		"plugin_failures": get_order_plugin_failures(order.name),
		"latest_comment": get_latest_comment(order.name),
	}


def get_company_ship_from_address(order) -> str | None:
	from frappe.contacts.doctype.address.address import get_company_address

	from commera.api.admin.customers import ADDRESS_LINE_FIELDS, format_address

	address_name = order.get("company_address") or (
		get_company_address(order.company).company_address if order.get("company") else None
	)
	if not can_read_order_address(address_name):
		return None
	address = frappe.db.get_value("Address", address_name, ADDRESS_LINE_FIELDS, as_dict=True)
	return format_address(address) if address else None


def get_order_phone(order) -> str | None:
	"""The number to call about the order: the order's contact, then the customer, then the address."""
	phone = (
		order.contact_mobile
		or order.contact_phone
		or frappe.db.get_value("Customer", order.customer, "mobile_no")
	)
	if not phone:
		address_name = order.shipping_address_name or order.customer_address
		if can_read_order_address(address_name):
			phone = frappe.db.get_value("Address", address_name, "phone")
	return phone or None


def can_read_order_address(address_name: str | None) -> bool:
	return bool(
		address_name
		and frappe.permissions.has_permission("Address", doc=address_name, ptype="read", print_logs=False)
	)


def get_latest_comment(sales_order: str) -> dict | None:
	"""The team's newest comment on the order, as one line of plain text."""
	comments = frappe.get_all(
		"Comment",
		filters={
			"reference_doctype": "Sales Order",
			"reference_name": sales_order,
			"comment_type": "Comment",
		},
		fields=["content", "owner", "creation"],
		order_by="creation desc",
		limit=1,
	)
	if not comments:
		return None
	# Tags become spaces first: strip_html alone runs "</p><p>" paragraphs together.
	text = " ".join(strip_html(re.sub(r"<[^>]*>", " ", comments[0].content or "")).split())
	return (
		{"text": text, "author": get_fullname(comments[0].owner), "at": comments[0].creation}
		if text
		else None
	)


def get_shipping_address(order) -> str | None:
	"""The address one part per line, as Customer detail shows it. Without an Address record, the order's
	own text, less the email and phone ERPNext appends: the customer panel shows those."""
	# customers.py imports this module, so the import stays local.
	from commera.api.admin.customers import ADDRESS_LINE_FIELDS, format_address

	address_name = order.get("shipping_address_name") or order.get("customer_address")
	if address_name:
		if not can_read_order_address(address_name):
			return None
		address = frappe.db.get_value("Address", address_name, ADDRESS_LINE_FIELDS, as_dict=True)
		if address:
			return format_address(address)
	lines = (
		get_address_lines(order.get("shipping_address") or order.get("address_display")) or ""
	).splitlines()
	labels = tuple(f"{label}:" for word in ("Email", "Phone") for label in (word.lower(), _(word).lower()))
	kept = [line for line in lines if not line.strip().lower().startswith(labels)]
	return "\n".join(kept) or None


def get_customer_summary(customer: str) -> dict:
	"""How many webshop orders the customer placed, how many were refunded in full, and what they spent,
	the figure the customer page shows."""
	# customer_payments.py imports this module, so the import stays local.
	from commera.api.admin.customer_payments import (
		build_order_count_term,
		build_refunded_order_count_term,
		read_customer_payments,
	)

	summary = {"orders": build_order_count_term(customer).run()[0][0], "currency": get_store_currency()}
	if frappe.has_permission("Payment Entry", ptype="read"):
		summary["spent"] = sum(flt(row.amount) for row in read_customer_payments(customer))
		summary["refunded_orders"] = build_refunded_order_count_term(customer).run()[0][0]
	return summary


def read_order(sales_order: str | int) -> frappe._dict:
	order = read_orders([sales_order]).get(cstr(sales_order))
	if not order:
		frappe.throw(_("Order {0} not found").format(sales_order), frappe.DoesNotExistError)
	return order


def read_orders(order_names: list, extra_fields: list | tuple = (), *, include_tags: bool = True) -> dict:
	"""Orders keyed by `cstr(name)` with their `lines`, `lifecycle` and `tags`, in the same number of
	queries however many there are. No permission check: every caller makes its own."""
	if not order_names:
		return {}

	orders = {
		cstr(order.name): order
		for order in frappe.get_all(
			"Sales Order", filters={"name": ["in", order_names]}, fields=[*ORDER_FIELDS, *extra_fields]
		)
	}
	if not orders:
		return {}

	found_names = list(orders)
	lines_by_order = read_order_lines(found_names)
	lifecycles = read_order_lifecycles(found_names)
	tags_by_order = {}
	if include_tags:
		for row in frappe.get_all(
			"Tag Link",
			filters={"document_type": "Sales Order", "document_name": ["in", found_names]},
			fields=["document_name", "tag"],
		):
			tags_by_order.setdefault(cstr(row.document_name), []).append(row.tag)

	for name, order in orders.items():
		order.lines = lines_by_order.get(name, [])
		order.lifecycle = lifecycles.get(name, frappe._dict())
		order.tags = tags_by_order.get(name, [])
	return orders


def read_order_lines(order_names: list[str]) -> dict[str, list]:
	lines = frappe.get_all(
		"Sales Order Item",
		filters={"parent": ["in", order_names], "parenttype": "Sales Order"},
		fields=[
			"name",
			"parent",
			"idx",
			"item_code",
			"item_name",
			"qty",
			"delivered_qty",
			"delivered_by_supplier",
			"rate",
			"amount",
			"image",
			"custom_code_discount",
			"custom_line_attributes",
		],
		order_by="idx asc",
	)

	# The size lives on the variant's child row, not on the order line.
	sizes_by_item_code = {}
	variant_by_item_code = {}
	option_by_item_code = {}
	product_title_by_item_code = {}
	item_codes = list({row.item_code for row in lines if row.item_code})
	if item_codes:
		color_size_item = frappe.qb.DocType("Color Size Item")
		variant = frappe.qb.DocType("Style Attribute Variant")
		configurator = frappe.qb.DocType("Style Attribute Configurator")
		template = frappe.qb.DocType("Item").as_("template")
		for row in (
			frappe.qb.from_(color_size_item)
			.join(variant)
			.on(variant.name == color_size_item.parent)
			.left_join(configurator)
			.on(configurator.name == variant.configurator)
			.left_join(template)
			.on(template.name == configurator.item_template)
			.select(
				color_size_item.item_code,
				color_size_item.size,
				color_size_item.parent,
				variant.attribute_value,
				template.item_name.as_("product_title"),
			)
			.where(color_size_item.item_code.isin(item_codes))
			.where(color_size_item.parenttype == "Style Attribute Variant")
		).run(as_dict=True):
			sizes_by_item_code.setdefault(cstr(row.item_code), row.size)
			variant_by_item_code.setdefault(cstr(row.item_code), row.parent)
			product_title_by_item_code.setdefault(cstr(row.item_code), row.product_title)
			if row.attribute_value != DEFAULT_OPTION_VALUE:
				option_by_item_code.setdefault(cstr(row.item_code), row.attribute_value)

	missing_image_codes = list({row.item_code for row in lines if row.item_code and not row.image})
	image_by_item_code = get_item_images(missing_image_codes) if missing_image_codes else {}

	lines_by_order = {}
	for row in lines:
		row.size = sizes_by_item_code.get(cstr(row.item_code))
		row.option = option_by_item_code.get(cstr(row.item_code))
		row.product_title = product_title_by_item_code.get(cstr(row.item_code))
		row._variant_parent = variant_by_item_code.get(cstr(row.item_code))
		row.image = row.image or image_by_item_code.get(row.item_code)
		lines_by_order.setdefault(cstr(row.parent), []).append(row)
	return lines_by_order


def get_order_plugin_failures(sales_order: str) -> list:
	commera_event = frappe.qb.DocType("Commera Event")
	delivery = frappe.qb.DocType("Commera Event Delivery")
	return query_deliveries(
		(commera_event.reference_doctype == "Sales Order")
		& (commera_event.reference_name == sales_order)
		& (delivery.status == "Failed")
	)


def describe_payment(order) -> dict:
	"""describe_payment_state for one order."""
	return describe_payment_state(order, read_paid_orders([order.name], orders={cstr(order.name): order}))


def can_fulfil_order(order, state) -> bool:
	"""Whether there is anything left for the owner to ship. per_delivered alone is not the answer: a
	return resets it, so a returned order used to offer a live "Fulfil order" button."""
	return (
		cint(order.docstatus) == 1
		and flt(order.per_delivered) < 100
		and state["key"] not in SETTLED_STAGES
		and bool(get_lines_the_store_ships(order.lines))
	)


@frappe.whitelist(methods=["POST"])
def confirm_order(sales_order: str):
	frappe.has_permission("Sales Order", doc=sales_order, ptype="submit", throw=True)

	order = frappe.get_doc("Sales Order", sales_order)
	if order.docstatus != 0:
		frappe.throw(_("Only an order waiting for confirmation can be confirmed."))
	order.submit()
	first_name = (order.customer_name or order.customer or "").split(" ")[0]
	log_fulfilment_event(
		order.name,
		_("Confirmed order for {0}").format(first_name or order.customer),
		"lucide-phone",
	)

	return {"sales_order": order.name}


@frappe.whitelist(methods=["POST"])
def fulfil_order(sales_order: str):
	"""Ship what is still outstanding on an order."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="submit", throw=True)
	frappe.has_permission("Delivery Note", ptype="create", throw=True)

	with latest_committed_reads():
		order = frappe.get_doc("Sales Order", sales_order, for_update=True)
	if order.docstatus != 1:
		frappe.throw(_("Only a confirmed order can be shipped."))
	if flt(order.per_delivered) >= 100:
		frappe.throw(_("This order has already been shipped."))
	if not get_lines_the_store_ships(order.items):
		frappe.throw(_("The items left on this order are shipped by their supplier, not from your store."))

	# A screen left open on a stale list can still reach here, so enforce and not just hide.
	lifecycle = read_order_lifecycles([order.name]).get(cstr(order.name), frappe._dict())
	state = describe_state(order, lifecycle)
	if state["key"] in SETTLED_STAGES:
		frappe.throw(_("This order is already {0} and needs nothing shipped.").format(state["label"]))

	delivery_note = make_delivery_note(sales_order)
	delivery_note.insert()
	delivery_note.submit()
	telemetry.capture("order_fulfilled")

	return {"delivery_note": delivery_note.name}


@frappe.whitelist()
@frappe.read_only()
def get_overview(order_status: str | None = None):
	"""The whole Home screen in one call. `order_status` narrows only the recent-orders panel; the
	figures cover every order the user may read."""
	frappe.has_permission("Sales Order", ptype="read", throw=True)
	frappe.has_permission("Item", ptype="read", throw=True)

	today = getdate()
	window_start = add_days(today, -(OVERVIEW_WINDOW_DAYS - 1))
	previous_start = add_days(window_start, -OVERVIEW_WINDOW_DAYS)
	previous_end = add_days(window_start, -1)

	current_window = read_sales_window(window_start, today)
	previous_window = read_sales_window(previous_start, previous_end)

	# The same orders as the list's To ship tab, so the figure and the tab never disagree.
	sales_order = frappe.qb.DocType("Sales Order")
	to_fulfil, oldest_open = get_permitted_orders_query(
		[Count("*"), Min(sales_order.transaction_date)], filters=[build_order_tab() == "to_ship"]
	).run()[0]

	published_now = frappe.db.count("Style Attribute Variant", {"is_published": 1})
	# Nothing records when an option went live, so creation stands in.
	# ponytail: creation date proxies the publish date, revisit if a publish log ever lands
	published_new = frappe.db.count(
		"Style Attribute Variant", {"is_published": 1, "creation": [">=", window_start]}
	)

	# Both panels show five rows while both tiles count the whole store, so the totals travel with the
	# preview: get_inventory already returns the filtered total, and limit=0 counts in the same pass.
	running_low = get_inventory(availability="low", page_length=OVERVIEW_PANEL_LENGTH)
	unpublishable = get_unpublishable_options(limit=0)

	return {
		"currency": get_store_currency(),
		"window_days": OVERVIEW_WINDOW_DAYS,
		"stats": [
			{
				"key": "revenue",
				"label": _("Revenue"),
				"value": flt(current_window.revenue),
				"format": "currency",
				"delta": percent_change(current_window.revenue, previous_window.revenue),
			},
			{
				"key": "orders",
				"label": _("Orders"),
				"value": cint(current_window.orders),
				"format": "number",
				"delta": percent_change(current_window.orders, previous_window.orders),
			},
			{
				"key": "to_fulfil",
				"label": _("Orders to ship"),
				"value": to_fulfil,
				"format": "number",
				"delta": None,
				"note": _("Oldest waiting since {0}").format(
					formatdate(
						oldest_open, "MMM d" if getdate(oldest_open).year == today.year else "MMM d, y"
					)
				)
				if oldest_open
				else _("Nothing waiting"),
			},
			{
				"key": "products_live",
				"label": _("Products live"),
				"value": published_now,
				"format": "number",
				"delta": percent_change(published_now, published_now - published_new),
			},
		],
		"recent_orders": get_orders(status=order_status, page_length=OVERVIEW_PANEL_LENGTH)["orders"],
		"running_low": running_low["rows"],
		"running_low_total": running_low["total"],
		"needs_attention": unpublishable[:OVERVIEW_PANEL_LENGTH],
		"needs_attention_total": len(unpublishable),
	}


def is_webshop_order(sales_order):
	"""What counts as a sale. Drafts count: a cash-on-delivery order is placed as a draft and is real
	revenue; only a cancelled order is out."""
	return (sales_order.docstatus < 2) & (sales_order.order_type == "Shopping Cart")


def read_sales_window(from_date, to_date):
	"""Revenue and order count for one date window. Sums base_grand_total, not grand_total: only the
	company-currency figure is addable across orders."""
	sales_order = frappe.qb.DocType("Sales Order")
	rows = (
		get_permitted_orders_query(
			[Sum(sales_order.base_grand_total).as_("revenue"), Count(sales_order.name).as_("orders")]
		)
		.where(is_webshop_order(sales_order))
		.where(sales_order.transaction_date >= from_date)
		.where(sales_order.transaction_date <= to_date)
	).run(as_dict=True)

	return rows[0] if rows else frappe._dict({"revenue": 0, "orders": 0})


def percent_change(current, previous):
	"""Month-over-month change, or None when there is no baseline to compare against."""
	previous = flt(previous)
	if not previous:
		return None
	return flt((flt(current) - previous) / previous * 100, 1)


def get_reporting_currency_symbol(currency):
	# Intl carries no narrow symbol for AED or SAR in a Latin locale and falls back to the code, so the
	# symbol has to come from the site's own Currency record.
	return frappe.get_cached_value("Currency", currency, "symbol") if currency else None
