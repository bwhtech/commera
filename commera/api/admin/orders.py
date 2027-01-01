# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.query_builder import Case, Order
from frappe.query_builder.functions import Coalesce, Count, Min, Sum
from frappe.utils import get_fullname
from frappe.utils.data import add_days, cint, cstr, flt, formatdate, getdate, strip_html

from commera.api.admin.inventory import get_inventory
from commera.api.admin.plugins import query_deliveries
from commera.catalog.publish import get_unpublishable_options
from commera.catalog.stock import lock_order_shortfalls
from commera.checkout.charges import get_order_charge_lines
from commera.discounts.allocations import get_allocations, get_discount_rows, get_price_discount_rows
from commera.emails.notifications import get_invoice_print_format
from commera.gift_cards.codes import mask_gift_card_code
from commera.gift_cards.refunds import read_gift_card_receipt_map
from commera.orders.digital import needs_shipping, pick_digital_names
from commera.orders.invoicing import build_order_invoices_query
from commera.orders.lifecycle import (
	MAX_PAGE_LENGTH,
	PAGE_LENGTH,
	SETTLED_STAGES,
	describe_progress,
	describe_state,
	get_in_transit_orders,
	get_manually_delivered_orders,
	get_orders_by_latest_shipment,
	get_returned_orders,
	get_unshipped_orders,
	read_order,
	read_order_lifecycles,
)
from commera.orders.packages import (
	FULFILMENT_LOG_SUBJECT,
	attach_package_label_revisions,
	build_label_order_context,
	format_shortfalls,
	get_company_ship_from_address,
	get_order_phone,
	get_shipping_address,
	log_fulfilment_event,
	payable_total,
	read_fulfilment_events,
	read_order_packages,
	validate_delivery_stock,
)
from commera.orders.payments import (
	can_record_payment,
	describe_payment_method,
	describe_payment_state,
	format_order_payments_detail,
	payment_read_scope,
	read_orders_payments_batch,
	read_paid_orders,
	zero_due_orders_query,
)
from commera.orders.pickup import get_pickup_store, is_store_pickup
from commera.orders.queries import get_permitted_orders_query, is_webshop_order
from commera.orders.refunds import cancel_order as cancel_order_and_refund
from commera.orders.status import get_lines_the_store_ships
from commera.platform import telemetry
from commera.platform.compat import make_delivery_note
from commera.platform.db import latest_committed_reads, retry_on_deadlock, retry_until_commit
from commera.platform.list_query import get_list_order_by, parse_list_conditions
from commera.platform.store_config import get_store_currency
from commera.sdk import STORE_ORDER_TYPE

# How many rows each Home panel shows before it sends the owner to the full screen.
OVERVIEW_PANEL_LENGTH = 5
OVERVIEW_WINDOW_DAYS = 30


# The columns the merchant can sort the list by, and the Sales Order fields behind them.
ORDER_SORT_FIELDS = {"date": "transaction_date", "total": "grand_total", "customer": "customer_name"}

# The Orders screen's tabs besides All. Every order is in exactly one; see build_order_tab.
ORDER_TABS = ("to_ship", "unpaid", "shipped", "closed")

# What the Filter control on the Orders screen may narrow by.
ORDER_FILTER_FIELDS = ("transaction_date", "customer", "grand_total", "custom_ecommerce_payment_mode")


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
			"total_qty",
			"per_delivered",
			"docstatus",
			"custom_ecommerce_payment_mode",
			"custom_ecommerce_status",
			"commera_contains_gift_card",
			"commera_digital_only",
			"custom_is_store_pickup",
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

	lifecycles = read_order_lifecycles(order_names, pick_digital_names(orders))
	paid_orders = read_paid_orders(order_names, orders=orders, permitted_payments=payment_read_scope())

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


def build_order_tab():
	"""Each order's one tab, pick_stage in SQL: closed (cancelled, returned, delivered, closed), shipped (all
	out, not delivered), unpaid (no payment, not COD), else to_ship (incl. unconfirmed COD, part-shipped)."""
	sales_order = frappe.qb.DocType("Sales Order")
	part_shipped = (
		(sales_order.per_delivered > 0) & (sales_order.per_delivered < 100) & (sales_order.status != "Closed")
	)

	is_mixed = (sales_order.commera_contains_gift_card == 1) & (sales_order.commera_digital_only == 0)

	def carrier_says(stage):
		return sales_order.name.isin(get_orders_by_latest_shipment(stage))

	return (
		Case()
		.when(sales_order.docstatus == 2, "closed")
		.when(
			(sales_order.commera_digital_only == 1) & (sales_order.custom_ecommerce_status == "Fulfilled"),
			"closed",
		)
		.when((sales_order.status != "Closed") & sales_order.name.isin(get_unshipped_orders()), "to_ship")
		.when(sales_order.name.isin(get_in_transit_orders()), "shipped")
		.when(sales_order.name.isin(get_returned_orders()), "closed")
		.when(
			(sales_order.per_delivered >= 100) & sales_order.name.isin(get_manually_delivered_orders()),
			"closed",
		)
		.when(carrier_says("returned"), "closed")
		.when(~part_shipped & carrier_says("delivered"), "closed")
		.when(~part_shipped & carrier_says("shipped"), "shipped")
		.when((sales_order.status == "Completed") | (sales_order.per_delivered >= 100), "shipped")
		.when(is_mixed & (sales_order.custom_ecommerce_status == "Delivered"), "closed")
		.when(is_mixed & (sales_order.custom_ecommerce_status == "Shipped"), "shipped")
		.when(sales_order.status == "Closed", "closed")
		.when(is_awaiting_payment(sales_order), "unpaid")
		.else_("to_ship")
	)


def is_awaiting_payment(sales_order):
	"""The SQL twin of describe_payment_state's "Payment pending"."""
	return (
		(Coalesce(sales_order.custom_ecommerce_payment_mode, "") != "COD")
		& sales_order.name.notin(build_paid_orders_query())
		& sales_order.name.notin(zero_due_orders_query())
	)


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
		"is_store_pickup": is_store_pickup(order),
	}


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
	from commera.orders.returns import eligible_quantities, return_rows

	if state not in (
		"delivered",
		"returned",
		"partially_returned",
		"shipped",
		"partly_fulfilled",
	) or not frappe.has_permission("Delivery Note", "read"):
		return {}
	rows = return_rows(name)
	notes = {row.parent for row in rows if row.qty < 0}
	visible = (
		frappe.get_list("Delivery Note", filters={"name": ["in", list(notes)]}, fields=["name", "docstatus"])
		if notes
		else []
	)
	eligible = eligible_quantities(rows) if frappe.has_permission("Delivery Note", "create") else {}
	return {"eligible": eligible, "notes": visible}


@frappe.whitelist()
@frappe.read_only()
def get_order(sales_order: str):
	"""Everything one order's screen needs, in one call."""
	frappe.has_permission("Sales Order", doc=sales_order, ptype="read", throw=True)
	order = read_order(sales_order)
	order_key = cstr(order.name)
	lifecycle = order.lifecycle
	charges = get_order_charges(order)
	permitted_payments = payment_read_scope()
	invoices_by_order: dict[str, list[str]] = {}
	allocated_by_order = read_orders_payments_batch(
		[order.name],
		orders={order_key: order},
		permitted_payments=permitted_payments,
		invoices_out=invoices_by_order,
	)
	paid_orders = read_paid_orders(
		[order.name],
		orders={order_key: order},
		permitted_payments=permitted_payments,
		allocated_by_order=allocated_by_order,
	)
	payment = paid_orders.get(order_key) or frappe._dict(received=0.0, refunded=0.0)
	payment_state = describe_payment_state(order, paid_orders)
	state = describe_state(order, lifecycle, payment_state)
	allocations = get_allocations(order)
	has_delivery_notes = bool(lifecycle.get("delivery_notes") or lifecycle.get("has_draft_delivery_note"))
	packages, unfulfilled_lines = read_order_packages(
		order.name,
		order.lines,
		order_status=order.custom_ecommerce_status or "",
		has_delivery_notes=has_delivery_notes,
	)
	can_read_payments = frappe.has_permission("Payment Entry", ptype="read")
	can_read_gift_cards = frappe.has_permission("Commera Gift Card", ptype="read")
	allocated_order = allocated_by_order.get(order_key)
	payments = (
		format_order_payments_detail(
			allocated_order,
			fallback_method=describe_payment_method(order.custom_ecommerce_payment_mode),
		)
		if can_read_payments
		else []
	)
	if payments and can_read_gift_cards and allocated_order:
		gift_card_receipt_map = read_gift_card_receipt_map(allocated_order.payments)
		for payment_row in payments:
			if gift_card_meta := gift_card_receipt_map.get(cstr(payment_row["id"])):
				payment_row["gift_card"] = gift_card_meta["gift_card"]
				payment_row["masked_code"] = gift_card_meta["masked_code"]
				payment_row["last_characters"] = gift_card_meta["last_characters"]
	issued_gift_cards = read_order_issued_gift_cards(order.name) if can_read_gift_cards else []
	refunds = sorted(payment.get("refunds", []), key=lambda refund: refund["date"])
	paid_amount = flt(payment.received)
	order_precision = frappe.get_precision("Sales Order", "grand_total", order.currency)
	phone = get_order_phone(order)
	shipping_address = get_shipping_address(order)
	company_name = (
		frappe.get_cached_value("Commera Settings", "Commera Settings", "store_name") or order.company
	)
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
	logged_rows, latest_comment_row = read_order_comments(order.name)
	fulfilment_events = read_fulfilment_events(order.name, order, payments, packages, logged_rows=logged_rows)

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
		"items_total": flt(order.total)
		+ sum(flt(row.custom_code_discount) * flt(row.qty) for row in order.lines),
		"order_discounts": get_price_discount_rows(order),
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
		"po_no": order.po_no or None,
		"b2b_quote": order.get("commera_b2b_quote") or None,
		"customer_summary": get_customer_summary(order.customer),
		"tags": order.tags,
		"needs_shipping": needs_shipping(order),
		"is_store_pickup": is_store_pickup(order),
		"pickup_store": get_pickup_store(order),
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
				"is_gift_card": cint(row.get("commera_is_gift_card")),
				"rate": flt(row.rate),
				"amount": flt(row.amount),
				"image": row.image,
				"discounts": get_discount_rows(allocations, line=row.idx),
			}
			for row in order.lines
		],
		"packages": packages,
		"unfulfilled_lines": unfulfilled_lines,
		"issued_gift_cards": issued_gift_cards,
		"fulfilment_events": fulfilment_events,
		"deliveries": lifecycle.get("printable_delivery_notes") or [],
		"invoices": invoices_by_order.get(order_key, []),
		"invoice_print_format": get_invoice_print_format(),
		"plugin_failures": get_order_plugin_failures(order.name),
		"latest_comment": format_latest_comment(latest_comment_row),
	}


def read_order_issued_gift_cards(sales_order: str) -> list[dict]:
	"""Return masked gift cards issued from or refunded onto `sales_order`."""
	rows = frappe.get_all(
		"Commera Gift Card",
		filters={"sales_order": sales_order},
		fields=[
			"name",
			"last_characters",
			"status",
			"source",
			"initial_value",
			"balance",
			"currency",
			"sales_order_item",
			"item_code",
			"recipient_name",
			"recipient_email",
			"send_on",
		],
		order_by="creation asc",
	)
	return [
		{
			"name": row.name,
			"masked_code": mask_gift_card_code(row.last_characters),
			"last_characters": row.last_characters,
			"status": row.status,
			"source": row.source,
			"initial_value": flt(row.initial_value, 2),
			"balance": flt(row.balance, 2),
			"currency": row.currency,
			"sales_order_item": row.sales_order_item,
			"item_code": row.item_code,
			"recipient_name": row.recipient_name or "",
			"recipient_email": row.recipient_email or "",
			"send_on": cstr(row.send_on) if row.send_on else None,
		}
		for row in rows
	]


def read_order_comments(sales_order: str) -> tuple[list, dict | None]:
	"""Fetch fulfilment log entries and the newest staff comment in a single tabComment query."""
	comment = frappe.qb.DocType("Comment")
	rows = (
		frappe.qb.from_(comment)
		.select(
			comment.name,
			comment.comment_type,
			comment.subject,
			comment.content,
			comment.owner,
			comment.creation,
		)
		.where(comment.reference_doctype == "Sales Order")
		.where(comment.reference_name == sales_order)
		.where(
			(comment.comment_type == "Comment")
			| ((comment.comment_type == "Info") & (comment.subject == FULFILMENT_LOG_SUBJECT))
		)
		.orderby(comment.creation, order=Order.desc)
		.run(as_dict=True)
	)
	logged_rows = [row for row in rows if row.comment_type == "Info"]
	latest_comment = next((row for row in rows if row.comment_type == "Comment"), None)
	return logged_rows, latest_comment


def format_latest_comment(row) -> dict | None:
	if not row:
		return None
	# Tags become spaces first: strip_html alone runs "</p><p>" paragraphs together.
	text = " ".join(strip_html(re.sub(r"<[^>]*>", " ", row.content or "")).split())
	return {"text": text, "author": get_fullname(row.owner), "at": row.creation} if text else None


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
	return format_latest_comment(comments[0]) if comments else None


def get_customer_summary(customer: str) -> dict:
	"""How many webshop orders the customer placed, how many were refunded in full, and what they spent,
	the figure the customer page shows."""
	# customer_payments.py imports this module, so the import stays local.
	from commera.api.admin.customer_payments import (
		build_order_count_term,
		read_customer_payment_metrics_batch,
	)

	summary = {"orders": build_order_count_term(customer).run()[0][0], "currency": get_store_currency()}
	if frappe.has_permission("Payment Entry", ptype="read"):
		spent, refunded_orders = read_customer_payment_metrics_batch([customer]).get(customer, (0.0, 0))
		summary["spent"] = spent
		summary["refunded_orders"] = refunded_orders
	return summary


def get_order_plugin_failures(sales_order: str) -> list:
	commera_event = frappe.qb.DocType("Commera Event")
	delivery = frappe.qb.DocType("Commera Event Delivery")
	return query_deliveries(
		(commera_event.reference_doctype == "Sales Order")
		& (commera_event.reference_name == sales_order)
		& (delivery.status == "Failed")
	)


def can_fulfil_order(order, state) -> bool:
	"""Whether there is anything left for the owner to ship. per_delivered alone is not the answer: a
	return resets it, so a returned order used to offer a live "Fulfil order" button."""
	return (
		cint(order.docstatus) == 1
		and order.status != "Closed"
		and flt(order.per_delivered) < 100
		and state["key"] not in SETTLED_STAGES
		and bool(get_lines_the_store_ships(order.lines))
	)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def confirm_order(sales_order: str):
	frappe.has_permission("Sales Order", doc=sales_order, ptype="submit", throw=True)

	order = frappe.get_doc("Sales Order", sales_order)
	if order.docstatus != 0:
		frappe.throw(_("Only an order waiting for confirmation can be confirmed."))
	validate_order_stock(order)
	order.submit()
	first_name = (order.customer_name or order.customer or "").split(" ")[0]
	log_fulfilment_event(
		order.name,
		_("Confirmed order for {0}").format(first_name or order.customer),
		"lucide-phone",
	)

	return {"sales_order": order.name}


@frappe.whitelist(methods=["POST"])
@retry_until_commit
def cancel_order(sales_order: str, expected_version: str | None = None):
	frappe.has_permission("Sales Order", doc=sales_order, ptype="submit", throw=True)
	cancel_order_and_refund(sales_order, by_staff=True, expected_version=expected_version)
	return {"sales_order": sales_order}


def validate_order_stock(order):
	if order.order_type != STORE_ORDER_TYPE or not order.custom_order_access_key:
		return
	if shortfalls := lock_order_shortfalls(order):
		frappe.throw(
			_("Not enough stock to confirm this order. {0}. Add stock, then confirm it again.").format(
				format_shortfalls(shortfalls)
			)
		)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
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

	if lifecycle.get("has_return"):
		from commera.orders.fulfilment_actions import fulfil_order_items

		return fulfil_order_items(sales_order)

	delivery_note = make_delivery_note(sales_order)
	gift_card_details = {cstr(row.name) for row in order.items if cint(row.get("commera_is_gift_card"))}
	if gift_card_details:
		delivery_note.items = [
			row for row in delivery_note.items if cstr(row.so_detail) not in gift_card_details
		]
		for index, row in enumerate(delivery_note.items, start=1):
			row.idx = index
		delivery_note.calculate_taxes_and_totals()
	delivery_note.insert()
	validate_delivery_stock(delivery_note)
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


def read_sales_window(from_date, to_date):
	"""Revenue and order count for one date window. Sums base_grand_total, excluding gift card items."""
	from commera.analytics.queries import summarize_merchandise_orders

	sales_order = frappe.qb.DocType("Sales Order")
	rows = (
		get_permitted_orders_query([sales_order.name, sales_order.base_grand_total])
		.where(is_webshop_order(sales_order))
		.where(sales_order.transaction_date >= from_date)
		.where(sales_order.transaction_date <= to_date)
	).run(as_dict=True)
	revenue, orders = summarize_merchandise_orders(rows)
	return frappe._dict({"revenue": revenue, "orders": orders})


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
