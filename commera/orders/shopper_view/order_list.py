import frappe
from frappe import _, _lt
from frappe.utils.data import cint, cstr, flt

from commera.orders.access import get_shopper_order_condition
from commera.orders.digital import pick_digital_names
from commera.orders.packages import (
	get_delivered_at,
	get_undated_shipments,
	read_package_shipments,
	resolve_package_hold,
	resolve_package_status,
)
from commera.orders.payments import describe_payment_state, read_paid_orders
from commera.orders.pickup import get_pickup_stores, is_store_pickup
from commera.orders.returns import read_return_windows
from commera.orders.shopper_view.digital import build_digital_headline, read_digital_orders
from commera.orders.shopper_view.labels import (
	format_day_label,
	format_item_count,
	format_money_plain,
	format_return_label,
	short_order_id,
)
from commera.orders.shopper_view.pickup import describe_pickup_next_step
from commera.orders.shopper_view.stages import resolve_bucket, resolve_customer_stage
from commera.sdk import account as shopper_account
from commera.sdk.orders import read_order_results
from commera.shipping.tracking import read_delivered_scans

# By what one date can say about the units left to return: see get_return_coverage.
RETURN_SUMMARIES = {
	"all": _lt("Returnable until {0}"),
	"some": _lt("Some items returnable until {0}"),
	"vary": _lt("First return window closes {0}"),
}

LIST_FILTERS = ("all", "attention", "active", "delivered", "closed")

MAX_FILTER_SCAN = 200


def build_order_list_view(page: int = 1, page_size: int = 10, status_filter: str = "all") -> dict:
	shopper = shopper_account.get_shopper()
	status_filter = status_filter if status_filter in LIST_FILTERS else "all"
	page = max(cint(page), 1)
	page_size = min(max(cint(page_size), 1), 50)

	sales_order = frappe.qb.DocType("Sales Order")
	from pypika import Order as PypikaOrder

	condition = get_shopper_order_condition(shopper)
	all_names = (
		frappe.qb.from_(sales_order)
		.select(sales_order.name)
		.where(condition)
		.orderby(sales_order.creation, order=PypikaOrder.desc)
		.limit(MAX_FILTER_SCAN)
		.run(pluck=True)
	)
	if not all_names:
		return {
			"orders": [],
			"total": 0,
			"all_total": 0,
			"page": 1,
			"page_size": page_size,
			"page_count": 1,
			"filter": status_filter,
			"counts": {k: 0 for k in LIST_FILTERS},
			"attention_orders": [],
		}

	raw_orders = read_order_results(all_names, (), include_tags=False)
	str_names = [cstr(name) for name in all_names if cstr(name) in raw_orders]
	signals = read_orders_package_signals(str_names)
	so_meta = {
		cstr(r.name): r
		for r in frappe.get_all(
			"Sales Order",
			filters={"name": ["in", str_names]},
			fields=[
				"name",
				"docstatus",
				"currency",
				"conversion_rate",
				"grand_total",
				"rounded_total",
				"custom_ecommerce_payment_mode",
				"commera_digital_only",
				"custom_is_store_pickup",
				"custom_store",
			],
		)
	}
	digital_names = pick_digital_names(so_meta.values())
	for name, digital in read_digital_orders(digital_names).items():
		signals[name]["digital"] = digital
	pickup_orders = {name: order for name, order in so_meta.items() if is_store_pickup(order)}
	pickup_stores = get_pickup_stores(
		list({order.custom_store for order in pickup_orders.values() if order.custom_store})
	)
	for name, order in pickup_orders.items():
		signals[name] |= {"is_store_pickup": True, "pickup_store": pickup_stores.get(order.custom_store)}
	paid_orders = read_paid_orders(str_names, orders=so_meta)
	return_period = cint(frappe.get_cached_value("Commera Settings", "Commera Settings", "return_period"))

	enriched = []
	counts = {k: 0 for k in LIST_FILTERS}
	attention_orders = []
	for name in str_names:
		order = shopper_account.without_staff_fields(raw_orders[name])
		sig = signals.get(name, {})
		meta = so_meta.get(name)
		payment_state = (
			describe_payment_state(meta, paid_orders) if meta else {"key": "paid", "label": _("Paid")}
		)
		badge = resolve_customer_stage(order, {**sig, "is_refunded": payment_state["key"] == "refunded"})
		bucket = resolve_bucket(badge["key"])
		next_step, is_urgent, hold_reason = build_list_next_step(
			order, badge, sig, payment_state, return_period
		)
		item_count = int(sum(flt(i["qty"]) for i in order["items"]))
		product_summary = build_product_summary(order["items"])
		total_amount = flt(order.get("rounded_total") or order.get("grand_total"))

		row = {
			**order,
			"short_id": short_order_id(name),
			"badge": badge,
			"bucket": bucket,
			"next_step": next_step,
			"hold_reason": hold_reason,
			"is_urgent": is_urgent,
			"item_count": item_count,
			"item_count_label": format_item_count(item_count),
			"product_summary": product_summary,
			"payment_state": payment_state,
			"total_amount": total_amount,
			"is_closed_total": badge["key"] in ("cancelled", "returned", "refunded"),
		}
		enriched.append(row)
		counts["all"] += 1
		counts[bucket] += 1
		if bucket == "attention":
			attention_orders.append(row)

	filtered = enriched if status_filter == "all" else [r for r in enriched if r["bucket"] == status_filter]
	total = len(filtered)
	page_count = max(((total + page_size - 1) // page_size), 1)
	page = min(page, page_count)
	start = (page - 1) * page_size
	page_rows = filtered[start : start + page_size]

	return {
		"orders": page_rows,
		"total": total,
		"all_total": counts["all"],
		"page": page,
		"page_size": page_size,
		"page_count": page_count,
		"filter": status_filter,
		"counts": counts,
		"attention_orders": attention_orders,
	}


def read_orders_package_signals(order_names: list[str]) -> dict[str, dict]:
	"""Batch-read package counts, holds, latest shipment statuses, and delivery dates for list rows."""
	signals = {
		name: {
			"packages_count": 0,
			"delivered_count": 0,
			"shipped_count": 0,
			"out_for_delivery": False,
			"preparing_count": 0,
			"held": None,
			"allocated_qty": 0.0,
			"delivered_at": None,
		}
		for name in order_names
	}
	if not order_names:
		return signals

	dn_items = frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": ["in", order_names], "docstatus": ["<", 2]},
		fields=["parent", "against_sales_order", "qty"],
	)
	if not dn_items:
		return signals

	dn_to_orders: dict[str, set[str]] = {}
	dn_qty_by_order: dict[tuple[str, str], float] = {}
	for row in dn_items:
		dn = cstr(row.parent)
		so = cstr(row.against_sales_order)
		dn_to_orders.setdefault(dn, set()).add(so)
		dn_qty_by_order[(dn, so)] = dn_qty_by_order.get((dn, so), 0.0) + flt(row.qty)

	notes = frappe.get_all(
		"Delivery Note",
		filters={"name": ["in", list(dn_to_orders)], "docstatus": ["<", 2], "is_return": 0},
		fields=[
			"name",
			"docstatus",
			"posting_date",
			"posting_time",
			"modified",
			"custom_fulfilment_status",
			"custom_fulfilment_on_hold",
			"custom_hold_reason",
			"custom_hold_note",
			"custom_held_at",
			"custom_delivered_at",
		],
	)
	if not notes:
		return signals

	shipments_by_dn = read_package_shipments([cstr(n.name) for n in notes])
	scans = read_delivered_scans(get_undated_shipments(notes, shipments_by_dn))

	for note in notes:
		dn_name = cstr(note.name)
		shipment = shipments_by_dn.get(dn_name)
		status = resolve_package_status(note, shipment)
		held = resolve_package_hold(note, shipment)
		is_ofd = bool(shipment and cstr(shipment.custom_shipment_status) == "Out For Delivery")
		delivered_at = get_delivered_at(note, shipment, scans)
		for so_name in dn_to_orders.get(dn_name, ()):
			sig = signals.get(so_name)
			if not sig:
				continue
			sig["packages_count"] += 1
			sig["allocated_qty"] += dn_qty_by_order.get((dn_name, so_name), 0.0)
			if held and not sig["held"]:
				sig["held"] = held
			if status == "delivered":
				sig["delivered_count"] += 1
				if delivered_at and (
					not sig["delivered_at"] or cstr(delivered_at) > cstr(sig["delivered_at"])
				):
					sig["delivered_at"] = delivered_at
			elif status == "fulfilled":
				sig["shipped_count"] += 1
				if is_ofd:
					sig["out_for_delivery"] = True
			else:
				sig["preparing_count"] += 1
	return signals


def build_list_next_step(
	order: dict, badge: dict, sig: dict, payment_state: dict, return_period: int
) -> tuple[str, bool, str]:
	"""Return `(summary_text, is_urgent, hold_reason)` without echoing the status badge label."""
	key = badge["key"]
	currency = order["currency"]
	total_amount = flt(order.get("rounded_total") or order.get("grand_total"))

	if key == "on_hold" and sig.get("held"):
		reason = cstr(sig["held"].get("reason") or _("Needs your confirmation"))
		return _("Action needed · {0}").format(reason), True, reason

	if key.startswith("gift_card_"):
		headline, subline = build_digital_headline(sig["digital"])
		is_failed = key == "gift_card_failed"
		return headline if is_failed else subline or headline, is_failed, ""

	if key in ("cancelled", "refunded"):
		if payment_state["key"] == "refunded":
			return _("Refunded {0}").format(format_money_plain(total_amount, currency)), False, ""
		if payment_state["key"] == "partially_refunded":
			return _("Refund partially issued"), False, ""
		if payment_state["key"] in ("paid", "partially_paid"):
			return _("Refund pending"), False, ""
		return _("Not charged"), False, ""

	if key == "returned":
		if payment_state["key"] == "refunded":
			return _("Refunded {0}").format(format_money_plain(total_amount, currency)), False, ""
		if payment_state["key"] == "partially_refunded":
			return _("Refund partially issued"), False, ""
		return _("Return completed"), False, ""

	pickup_step = None
	if sig.get("is_store_pickup"):
		amount_to_pay = format_money_plain(total_amount, currency) if payment_state["key"] == "cod" else ""
		pickup_step = describe_pickup_next_step(key, sig, count_unfulfilled(order, sig), amount_to_pay)
		if pickup_step and key != "delivered":
			return pickup_step, False, ""

	if key == "delivered":
		delivered_date = format_day_label(sig.get("delivered_at"), lowercase_relative=True)
		parts = [
			pickup_step
			or (_("Delivered {0}").format(delivered_date) if delivered_date else _("All items delivered"))
		]
		if return_period:
			windows = read_return_windows(order["name"], return_period)
			if label := format_return_label(windows, RETURN_SUMMARIES):
				parts.append(label)
		return " · ".join(parts), False, ""

	if key in ("partly_delivered", "partly_fulfilled"):
		unfulfilled = count_unfulfilled(order, sig)
		parts = []
		if sig.get("delivered_count"):
			n = sig["delivered_count"]
			parts.append(_("1 package delivered") if n == 1 else _("{0} packages delivered").format(n))
		if sig.get("shipped_count"):
			n = sig["shipped_count"]
			parts.append(_("1 in transit") if n == 1 else _("{0} in transit").format(n))
		if sig.get("preparing_count"):
			n = sig["preparing_count"]
			parts.append(_("1 preparing") if n == 1 else _("{0} preparing").format(n))
		if unfulfilled > 0:
			parts.append(
				_("1 unit awaiting shipment")
				if unfulfilled == 1
				else _("{0} units awaiting shipment").format(unfulfilled)
			)
		return " · ".join(parts) if parts else _("Shipping in separate packages"), False, ""

	if key == "out_for_delivery":
		if payment_state["key"] == "cod":
			return (
				_("Arriving today · Pay {0} on delivery").format(format_money_plain(total_amount, currency)),
				False,
				"",
			)
		return _("Arriving today with courier"), False, ""

	if key == "shipped":
		if payment_state["key"] == "cod":
			return (
				_("On the way · Pay {0} on delivery").format(format_money_plain(total_amount, currency)),
				False,
				"",
			)
		return _("On the way to your address"), False, ""

	if key in ("packed", "delivery_note_drafted"):
		return _("Packing your items for dispatch"), False, ""

	if key == "to_fulfil":
		return _("Confirmed · Ships soon"), False, ""

	if key == "confirmation_pending":
		if payment_state["key"] == "cod":
			return _("Awaiting store confirmation · Cash on delivery"), False, ""
		return _("Awaiting store confirmation"), False, ""

	return "", False, ""


def count_unfulfilled(order: dict, sig: dict) -> int:
	total_qty = sum(flt(item["qty"]) for item in order["items"])
	return max(int(round(total_qty - sig.get("allocated_qty", 0.0))), 0)


def build_product_summary(items: list[dict]) -> dict:
	if not items:
		return {"primary_title": _("Order items"), "extra_count": 0, "thumbnails": [], "is_gift_card": False}
	primary_title = cstr(items[0].get("title") or items[0].get("item_code"))
	extra_count = max(len(items) - 1, 0)
	thumbnails = [item.get("image") for item in items[:3]]
	return {
		"primary_title": primary_title,
		"extra_count": extra_count,
		"thumbnails": thumbnails,
		"is_gift_card": bool(items[0].get("is_gift_card")),
	}
