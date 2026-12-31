from urllib.parse import quote

import frappe
from frappe import _, _lt
from frappe.utils.data import cint, cstr, flt, now_datetime

from commera.commera_payment_gateways.shopper_payment import get_order_gateway_details
from commera.discounts.allocations import get_order_discount_rows
from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
from commera.gift_cards.presentation import format_recipient_summary, get_order_payment_breakdown
from commera.localization import url as localized_url
from commera.orders.access import OWNER_ACCESS
from commera.orders.cancellation import can_cancel_order
from commera.orders.digital import needs_shipping
from commera.orders.packages import read_order_packages
from commera.orders.payments import describe_payment_method, describe_payment_state, read_paid_orders
from commera.orders.shopper_view.digital import read_digital_orders
from commera.orders.shopper_view.headline import build_headline
from commera.orders.shopper_view.labels import (
	format_day_label,
	format_event_timestamp,
	format_item_count,
	format_item_return_dates,
	format_money_plain,
	format_return_label,
	format_short_date,
	normalize_carrier_status,
	short_order_id,
)
from commera.orders.shopper_view.stages import resolve_customer_stage
from commera.orders.shopper_view.stepper import build_stepper
from commera.sdk import account as shopper_account
from commera.shipping.pickup import get_directions_url, get_pickup_addresses

RETURN_HEADLINES = {
	"all": _lt("Eligible for return until {0}"),
	"some": _lt("Some items are eligible for return until {0}"),
	"vary": _lt("Return dates vary by package. The first is {0}"),
}


def build_order_detail_view(order_id: str, order_key: str | None = None) -> dict:
	order = shopper_account.get_order(order_id, order_key)
	order_name = cstr(order["name"])
	is_owner = order["access"] == OWNER_ACCESS
	is_limited = order["access"] == "limited"

	so_doc = frappe.get_doc("Sales Order", order_name)
	packages_raw, unfulfilled_raw = read_order_packages(
		order_name, so_doc.items, order_status=so_doc.custom_ecommerce_status
	)

	shipment_names = [p["shipment"] for p in packages_raw if p.get("shipment")]
	shipment_statuses = {}
	if shipment_names:
		for sh in frappe.get_all(
			"Shipment",
			filters={"name": ["in", shipment_names]},
			fields=["name", "custom_shipment_status"],
		):
			shipment_statuses[cstr(sh.name)] = cstr(sh.custom_shipment_status)
	events_by_shipment = read_shipment_events_map(shipment_names)

	invoice_url = None
	return_info = {
		"can_return": False,
		"return_by": None,
		"return_by_label": "",
		"return_headline": "",
		"windows": [],
		"reasons": [],
		"returned_items": [],
		"pending_items": [],
	}
	if is_owner and not order["is_cancelled"]:
		invoice_url = shopper_account.get_invoice_url(order_name)
		raw_ret = shopper_account.get_return_options(order_name)
		return_info = {
			**raw_ret,
			"return_by_label": format_short_date(raw_ret["return_by"]),
			"return_headline": format_return_label(raw_ret["windows"], RETURN_HEADLINES),
		}

	returned_set = set(return_info.get("returned_items") or [])
	pending_return_set = set(return_info.get("pending_items") or [])

	items_by_line = {cstr(item["line_id"]): item for item in order["items"]}
	items_by_code = {cstr(item["item_code"]): item for item in order["items"]}

	def hydrate_line(raw_line: dict) -> dict:
		base = (
			items_by_line.get(cstr(raw_line.get("so_detail")))
			or items_by_code.get(cstr(raw_line.get("item_code")))
			or {}
		)
		qty = flt(raw_line.get("qty"))
		rate = flt(raw_line.get("rate") or base.get("rate"))
		amount = flt(raw_line.get("amount")) if raw_line.get("amount") is not None else flt(qty * rate)
		code = cstr(raw_line.get("item_code") or base.get("item_code"))
		return {
			"line_id": cstr(raw_line.get("so_detail") or base.get("line_id") or code),
			"item_code": code,
			"title": base.get("title") or code,
			"size": base.get("size"),
			"image": base.get("image"),
			"is_gift_card": bool(base.get("is_gift_card")),
			"qty": int(qty) if qty.is_integer() else qty,
			"rate": rate,
			"amount": amount,
			"is_returned": code in returned_set,
			"is_return_pending": code in pending_return_set,
			"recipient_summary": (None if is_limited else format_recipient_summary(base.get("attributes"))),
		}

	unfulfilled_items = (
		[]
		if order["is_cancelled"] or order["stage"]["key"] == "returned"
		else [hydrate_line(l) for l in unfulfilled_raw]
	)
	digital_items = (
		[]
		if order["is_cancelled"]
		else [
			hydrate_line(
				{
					"so_detail": cstr(row.name),
					"item_code": row.item_code,
					"qty": row.qty,
					"rate": row.rate,
					"amount": row.amount,
				}
			)
			for row in so_doc.items
			if cint(row.get("commera_is_gift_card"))
		]
	)

	packages = []
	held_packages = []
	total_packages = len(packages_raw)
	has_unfulfilled = bool(unfulfilled_items)

	for pkg in packages_raw:
		sh_name = pkg.get("shipment")
		sh_status = shipment_statuses.get(sh_name, "") if sh_name else ""
		events = events_by_shipment.get(sh_name, []) if sh_name else []
		pkg_lines = [hydrate_line(line) for line in pkg.get("lines") or []]
		pkg_qty_total = int(sum(flt(l["qty"]) for l in pkg_lines))
		all_returned = bool(pkg_lines) and all(l["is_returned"] for l in pkg_lines)
		is_unshipped_hold = (
			bool(pkg.get("held")) and pkg["status"] == "in_progress" and not pkg.get("tracking")
		)

		if all_returned:
			pkg_badge = {"key": "returned", "label": _("Returned")}
			delivered_date = format_short_date(pkg.get("delivered_at"))
			pkg_subtitle = (
				_("Originally delivered {0}").format(delivered_date)
				if delivered_date
				else _("Items returned")
			)
		elif pkg.get("held"):
			pkg_badge = {"key": "on_hold", "label": _("On hold")}
			pkg_subtitle = cstr(pkg["held"].get("reason") or _("Held at fulfilment"))
			held_packages.append(
				{
					"no": pkg["no"],
					"reason": cstr(pkg["held"].get("reason") or _("On hold")),
					"note": cstr(pkg["held"].get("note") or ""),
				}
			)
		elif pkg["status"] == "delivered":
			pkg_badge = {"key": "delivered", "label": _("Delivered")}
			delivered_date = format_day_label(pkg.get("delivered_at"), lowercase_relative=True)
			pkg_subtitle = _("Delivered {0}").format(delivered_date) if delivered_date else _("Delivered")
		elif pkg["status"] == "fulfilled":
			if sh_status == "Out For Delivery":
				pkg_badge = {"key": "out_for_delivery", "label": _("Out for delivery")}
				pkg_subtitle = _("Out with courier")
			else:
				pkg_badge = {"key": "shipped", "label": _("In transit")}
				pkg_subtitle = _("No delivery estimate yet")
		else:
			pkg_badge = {"key": "delivery_note_drafted", "label": _("Preparing")}
			pkg_subtitle = _("Being packed for dispatch")

		# Consistent package naming: never promise "of 2" when unfulfilled items are still unallocated!
		if is_unshipped_hold and total_packages == 1:
			pkg_title = _("Items on hold")
		elif total_packages > 1 and not has_unfulfilled:
			pkg_title = _("Package {0} of {1}").format(pkg["no"], total_packages)
		elif total_packages > 1:
			pkg_title = _("Package {0}").format(pkg["no"])
		elif all_returned:
			pkg_title = _("Returned package")
		else:
			pkg_title = _("Package")

		# Suppress redundant package badge on single-package or single-group hold cards where title/header already shows it.
		show_badge = (total_packages > 1 or has_unfulfilled) and not (
			is_unshipped_hold and total_packages == 1
		)

		packages.append(
			{
				"id": pkg["id"],
				"no": pkg["no"],
				"total_packages": total_packages,
				"title": pkg_title,
				"status": pkg["status"],
				"badge": pkg_badge,
				"show_badge": show_badge,
				"all_returned": all_returned,
				"subtitle": pkg_subtitle,
				"held": pkg.get("held"),
				"tracking": pkg.get("tracking"),
				"show_track_cta": bool(
					pkg.get("tracking") and pkg["tracking"].get("url") and not all_returned
				),
				"events": events,
				"latest_event": events[0] if events else None,
				"older_events": events[1:] if len(events) > 1 else [],
				"lines": pkg_lines,
				"item_count_label": format_item_count(pkg_qty_total),
				"created_at": pkg.get("created_at"),
				"fulfilled_at": pkg.get("fulfilled_at"),
				"delivered_at": pkg.get("delivered_at"),
			}
		)

	sig = {
		"packages_count": len(packages),
		"delivered_count": sum(1 for p in packages if p["status"] == "delivered" and not p["all_returned"]),
		"shipped_count": sum(1 for p in packages if p["status"] == "fulfilled"),
		"out_for_delivery": any(p["badge"]["key"] == "out_for_delivery" for p in packages),
		"preparing_count": sum(1 for p in packages if p["status"] == "in_progress"),
		"held": held_packages[0] if held_packages else None,
		"allocated_qty": sum(flt(l["qty"]) for p in packages for l in p["lines"]),
		"delivered_at": max((p["delivered_at"] for p in packages if p.get("delivered_at")), default=None),
	}
	is_digital_only = not needs_shipping(so_doc)
	sig["digital"] = read_digital_orders([order_name]).get(order_name) if is_digital_only else None
	badge = resolve_customer_stage(order, sig)

	paid_orders = read_paid_orders([order_name], orders={order_name: so_doc})
	payment_totals = paid_orders.get(order_name) or frappe._dict(received=0.0, refunded=0.0, refunded_on=None)
	payment_state = describe_payment_state(so_doc, paid_orders)
	total_amount = flt(order.get("rounded_total") or order.get("grand_total"))
	refunded_amount = flt(payment_totals.get("refunded"))
	paid_amount = flt(payment_totals.get("received"))
	cod_due_amount = (
		max(total_amount - paid_amount, 0.0)
		if (payment_state["key"] == "cod" and not order["is_cancelled"] and badge["key"] != "returned")
		else 0.0
	)
	payment_method = None if is_limited else describe_payment_method(order.get("payment_mode"))
	receipt = {} if is_limited else get_order_gateway_details([order_name]).get(order_name, {})

	payment_summary = {
		"state_key": payment_state["key"],
		"label": payment_state["label"],
		"method": payment_method,
		"paid_amount": paid_amount,
		"refunded_amount": refunded_amount,
		"net_paid": max(paid_amount - refunded_amount, 0.0),
		"refunded_on_label": format_short_date(payment_totals.get("refunded_on"))
		if payment_totals.get("refunded_on")
		else "",
		"cod_due_amount": cod_due_amount,
		"is_not_charged": payment_state["key"] == "not_charged",
		"receipt": receipt.get("receipt"),
		"receipt_label": receipt.get("receipt_label"),
		"paid_from": receipt.get("paid_from"),
	}

	# Reconciled order discounts + tax ratio for accurate return refund estimates
	discount_rows = get_order_discount_rows(so_doc)
	items_subtotal = flt(order.get("total"))
	exclusive_tax_total = sum(flt(t["amount"]) for t in order.get("taxes") or [] if not t.get("included"))
	order_discount_total = sum(flt(d["amount"]) for d in discount_rows)
	net_merchandise_total = max(items_subtotal - order_discount_total + exclusive_tax_total, 0.0)
	refund_multiplier = (net_merchandise_total / items_subtotal) if items_subtotal > 0 else 1.0
	has_return_tax_adjustment = exclusive_tax_total > 0 or order_discount_total > 0

	returnable_items = []
	if is_owner and return_info.get("can_return"):
		for item in order["items"]:
			code = cstr(item["item_code"])
			if code in returned_set or code in pending_return_set:
				continue
			eligible_qty = flt(return_info["eligible"].get(code))
			if eligible_qty > 0:
				rate = flt(item["rate"])
				returnable_items.append(
					{
						"item_code": code,
						"title": item["title"],
						"size": item.get("size"),
						"image": item.get("image"),
						"max_qty": int(eligible_qty) if eligible_qty.is_integer() else eligible_qty,
						"rate": rate,
						"refund_per_unit": round(rate * refund_multiplier, 2),
						"return_by_label": format_item_return_dates(code, return_info["windows"]),
					}
				)

	can_return = bool(returnable_items)
	can_cancel = is_owner and can_cancel_order(
		so_doc, check_owner=False, has_held_packages=bool(held_packages)
	)

	cancelled_on_phrase = (
		format_day_label(so_doc.modified, lowercase_relative=True, include_year=True, with_on_prefix=True)
		if order["is_cancelled"]
		else ""
	)
	cancelled_on_label = format_short_date(so_doc.modified) if order["is_cancelled"] else ""
	returned_on = None
	if badge["key"] == "returned":
		ret_notes = frappe.get_all(
			"Delivery Note Item",
			filters={"against_sales_order": order_name, "docstatus": 1, "qty": ["<", 0]},
			fields=["parent"],
			limit=1,
		)
		if ret_notes:
			returned_on = frappe.db.get_value("Delivery Note", ret_notes[0].parent, "posting_date")

	hero_headline, hero_subline = build_headline(
		order,
		badge,
		sig,
		packages,
		unfulfilled_items,
		payment_summary,
		return_info,
		can_cancel,
		cancelled_on_phrase,
	)
	stepper = build_stepper(
		badge["key"],
		order["placed_on"],
		packages,
		unfulfilled_items,
		payment_summary=payment_summary,
		returned_on=returned_on,
	)

	unfulfilled_qty_total = int(sum(flt(i["qty"]) for i in unfulfilled_items))
	cancelled_items = (
		[
			hydrate_line(
				{
					"item_code": i["item_code"],
					"so_detail": i["line_id"],
					"qty": i["qty"],
					"rate": i["rate"],
					"amount": i["amount"],
				}
			)
			for i in order["items"]
		]
		if order["is_cancelled"]
		else []
	)
	cancelled_qty_total = int(sum(flt(i["qty"]) for i in cancelled_items))

	hold_is_address = bool(held_packages and "address" in cstr(held_packages[0].get("reason", "")).lower())

	is_store_pickup = bool(cint(so_doc.get("custom_is_store_pickup")))
	pickup_store = (
		None
		if (is_limited or not is_store_pickup)
		else get_pickup_store(cstr(so_doc.get("custom_store") or ""))
	)
	delivery_option = (
		None if (is_limited or order["is_cancelled"]) else cstr(so_doc.get("custom_delivery_option") or "")
	)
	recipient_name = None
	if not is_limited and not is_store_pickup and order.get("shipping_address"):
		recipient_name = cstr(
			order.get("customer_name") or order["shipping_address"].get("address_title") or ""
		)

	payment_breakdown = (
		{
			"has_gift_cards": False,
			"gift_cards": [],
			"gift_card_total": 0.0,
			"gateway_payments": [],
			"gateway_total": 0.0,
			"remaining_due": 0.0,
		}
		if is_limited
		else get_order_payment_breakdown(so_doc)
	)
	has_gift_card_tender = bool(
		payment_breakdown.get("has_gift_cards") and flt(payment_breakdown.get("gift_card_total")) > 0
	)
	gateway_payments = payment_breakdown.get("gateway_payments") or []
	gateway_label = gateway_payments[0]["label"] if gateway_payments else None
	if (
		not gateway_label
		and payment_summary["method"]
		and order.get("payment_mode") != GIFT_CARD_PAYMENT_MODE
	):
		gateway_label = payment_summary["method"]

	# Specific cancel confirmation message using real payment state and amount.
	if payment_summary["paid_amount"] > 0:
		paid_str = format_money_plain(payment_summary["paid_amount"], order["currency"])
		if has_gift_card_tender and gateway_label and flt(payment_breakdown.get("gateway_total")) > 0:
			cancel_notice = _(
				"This cannot be undone. {0} will be refunded across your original payment methods (gift card and {1})."
			).format(paid_str, gateway_label)
		elif payment_summary["method"]:
			cancel_notice = _("This cannot be undone. {0} will be refunded via {1}.").format(
				paid_str, payment_summary["method"]
			)
		else:
			cancel_notice = _(
				"This cannot be undone. {0} will be refunded to your original payment method once processed."
			).format(paid_str)
	else:
		cancel_notice = _("This cannot be undone. No payment has been collected for this order.")
	if digital_items:
		cancel_notice = f"{cancel_notice} {_('Any gift cards bought in this order will be disabled.')}"

	digital_qty_total = int(sum(flt(i["qty"]) for i in digital_items))

	return {
		"order": order,
		"short_id": short_order_id(order_name),
		"is_owner": is_owner,
		"is_limited": is_limited,
		"is_digital_only": is_digital_only,
		"is_store_pickup": is_store_pickup,
		"pickup_store": pickup_store,
		"is_terminal": badge["key"] in ("cancelled", "returned"),
		"badge": badge,
		"hero_headline": hero_headline,
		"hero_subline": hero_subline,
		"stepper": stepper,
		"hold_alert": held_packages[0] if held_packages else None,
		"hold_is_address": hold_is_address,
		"packages": packages,
		"digital_items": digital_items,
		"digital_count_label": format_item_count(digital_qty_total),
		"unfulfilled_items": unfulfilled_items,
		"unfulfilled_count_label": format_item_count(unfulfilled_qty_total),
		"cancelled_items": cancelled_items,
		"cancelled_count_label": format_item_count(cancelled_qty_total),
		"discount_rows": discount_rows,
		"total_amount": total_amount,
		"payment_summary": payment_summary,
		"payment_breakdown": payment_breakdown,
		"delivery_option": delivery_option,
		"recipient_name": recipient_name,
		"invoice_url": invoice_url,
		"can_cancel": can_cancel,
		"cancel_notice": cancel_notice,
		"can_return": can_return,
		"returnable_items": returnable_items,
		"has_return_tax_adjustment": has_return_tax_adjustment,
		"return_info": return_info,
		"support": get_support_contact(order_name),
		"cancelled_on_label": cancelled_on_label,
	}


def read_shipment_events_map(shipment_names: list[str]) -> dict[str, list[dict]]:
	if not shipment_names:
		return {}
	now = now_datetime()
	events_by_shipment: dict[str, list[dict]] = {}
	for ev in frappe.get_all(
		"Shipping Tracking Event",
		filters={"parent": ["in", shipment_names], "parenttype": "Shipment"},
		fields=["parent", "timestamp", "status", "location", "message"],
		order_by="timestamp desc",
	):
		events_by_shipment.setdefault(cstr(ev.parent), []).append(
			{
				"timestamp": cstr(ev.timestamp),
				"time_label": format_event_timestamp(ev.timestamp, now),
				"status": normalize_carrier_status(ev.status),
				"location": cstr(ev.location or ""),
				"message": cstr(ev.message or normalize_carrier_status(ev.status)),
			}
		)
	return events_by_shipment


def get_support_contact(order_name: str = "") -> dict:
	email = (
		frappe.db.get_single_value("Commera Settings", "support_email")
		if frappe.get_meta("Commera Settings").has_field("support_email")
		else None
	)
	if not email:
		email = frappe.db.get_value(
			"Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "email_id"
		)
	if email:
		subject = _("Order {0}").format(order_name) if order_name else _("Order support")
		return {
			"email": email,
			"href": f"mailto:{email}?subject={quote(subject)}",
			"is_email": True,
		}
	# Fall back to store contact page so "Contact support" is always a real, working action.
	contact_route = None
	if frappe.db.exists("DocType", "Shop Web Page"):
		contact_route = frappe.db.get_value(
			"Shop Web Page",
			{
				"published": 1,
				"route": [
					"in",
					["contact", "contact-us", "support", "help", "pages/contact", "pages/contact-us"],
				],
			},
			"route",
		)
	href = localized_url(f"/{contact_route.lstrip('/')}") if contact_route else localized_url("/contact")
	return {"email": None, "href": href, "is_email": False}


def get_pickup_store(store: str) -> dict | None:
	if not store:
		return None
	address = get_pickup_addresses([store]).get(store)
	if not address:
		return {
			"title": store,
			"address_line1": "",
			"address_line2": "",
			"city": "",
			"state": "",
			"pincode": "",
			"country": "",
			"phone": "",
			"directions_url": None,
		}
	return {
		"title": cstr(address.get("address_title") or store),
		"address_line1": cstr(address.get("address_line1") or ""),
		"address_line2": cstr(address.get("address_line2") or ""),
		"city": cstr(address.get("city") or ""),
		"state": cstr(address.get("state") or ""),
		"pincode": cstr(address.get("pincode") or ""),
		"country": cstr(address.get("country") or ""),
		"phone": cstr(address.get("phone") or ""),
		"directions_url": get_directions_url(address.get("custom_store_location")) or None,
	}
