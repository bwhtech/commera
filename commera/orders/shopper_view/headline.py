import re

from frappe import _
from frappe.utils.data import cstr, flt

from commera.orders.shopper_view.digital import build_digital_headline
from commera.orders.shopper_view.labels import format_day_label, format_money_plain
from commera.orders.shopper_view.pickup import build_pickup_headline


def build_headline(
	order: dict,
	badge: dict,
	sig: dict,
	packages: list[dict],
	unfulfilled_items: list[dict],
	payment_summary: dict,
	return_info: dict,
	can_cancel: bool,
	cancelled_on_label: str = "",
) -> tuple[str, str]:
	key = badge["key"]
	currency = order["currency"]

	if key.startswith("gift_card_"):
		return build_digital_headline(sig["digital"])
	is_store_pickup = sig.get("is_store_pickup")
	if is_store_pickup and (headline := build_pickup_headline(key, sig, unfulfilled_items, return_info)):
		return headline
	if key == "on_hold":
		hold_reason = cstr((sig.get("held") or {}).get("reason") or "").lower()
		subline = (
			_("We'll resume packing as soon as your delivery address is confirmed")
			if "address" in hold_reason and not is_store_pickup
			else _("We'll resume packing once this hold is resolved")
		)
		return (_("Fulfilment paused"), subline)
	if key == "cancelled":
		date_clause = (
			_("Cancelled {0}").format(cancelled_on_label) if cancelled_on_label else _("Order cancelled")
		)
		p_key = payment_summary["state_key"]
		if p_key == "refunded":
			return (
				date_clause,
				_("Refund of {0} has been issued").format(
					format_money_plain(payment_summary["refunded_amount"], currency)
				),
			)
		if p_key == "partially_refunded":
			return (
				date_clause,
				_("{0} refunded so far").format(
					format_money_plain(payment_summary["refunded_amount"], currency)
				),
			)
		if p_key in ("paid", "partially_paid"):
			return (date_clause, _("Your refund is being processed"))
		if sig.get("digital"):
			return date_clause, ""
		return (
			date_clause,
			_("This order was cancelled before pickup")
			if is_store_pickup
			else _("This order was cancelled before shipment"),
		)
	if key == "refunded":
		return (
			_("Order refunded"),
			_("Refund of {0} has been issued").format(
				format_money_plain(payment_summary["refunded_amount"], currency)
			),
		)
	if key == "returned":
		if payment_summary["state_key"] == "refunded":
			amount_str = format_money_plain(payment_summary["refunded_amount"], currency)
			if payment_summary["refunded_on_label"]:
				subline = _("{0} refunded on {1}").format(amount_str, payment_summary["refunded_on_label"])
			else:
				subline = _("{0} refunded").format(amount_str)
			return (_("Order returned and refunded"), subline)
		return (_("Order returned"), _("Your returned items have been received"))
	if key == "delivered":
		delivered_phrase = format_day_label(
			sig.get("delivered_at"), lowercase_relative=True, include_year=True, with_on_prefix=True
		)
		headline = (
			_("Delivered {0}").format(delivered_phrase)
			if delivered_phrase
			else _("Your order has been delivered")
		)
		if return_info.get("can_return") and return_info.get("return_headline"):
			return headline, return_info["return_headline"]
		return headline, _("All items in this order have been delivered")
	if key in ("partly_delivered", "partly_fulfilled"):
		delivered_n = sig.get("delivered_count", 0)
		shipped_n = sig.get("shipped_count", 0)
		if unfulfilled_items:
			headline = _("Your order is arriving separately")
		elif len(packages) > 1:
			headline = _("Your order is arriving in {0} packages").format(len(packages))
		else:
			headline = _("Part of your order has shipped")
		bits = []
		if delivered_n:
			bits.append(
				_("1 package delivered")
				if delivered_n == 1
				else _("{0} packages delivered").format(delivered_n)
			)
		if shipped_n:
			bits.append(_("1 in transit") if shipped_n == 1 else _("{0} in transit").format(shipped_n))
		if unfulfilled_items:
			unfulfilled_qty = int(sum(flt(i["qty"]) for i in unfulfilled_items))
			bits.append(
				_("1 unit awaiting shipment")
				if unfulfilled_qty == 1
				else _("{0} units awaiting shipment").format(unfulfilled_qty)
			)
		return headline, " · ".join(bits)
	if key == "out_for_delivery":
		courier = packages[0]["tracking"]["courier"] if packages and packages[0].get("tracking") else ""
		latest_msg = (
			cstr(packages[0]["latest_event"].get("message") or "")
			if packages and packages[0].get("latest_event")
			else ""
		)
		eta_match = re.search(r"(expected\b[^.]+)", latest_msg, re.IGNORECASE)
		eta_text = eta_match.group(1).strip() if eta_match else ""
		if eta_text and packages and packages[0].get("latest_event"):
			# Avoid repeating the promoted ETA verbatim in the latest scan headline right below.
			cleaned = re.sub(
				r"\s*[\u2014\u2013-]\s*expected\b[^.]+", "", latest_msg, flags=re.IGNORECASE
			).strip()
			if cleaned:
				packages[0]["latest_event"]["message"] = cleaned
		# Avoid repeating "today" right underneath the "Arriving today" headline.
		eta_display = re.sub(r"\btoday\s+", "", eta_text, flags=re.IGNORECASE).strip() if eta_text else ""
		if courier and eta_display:
			sub = _("{0} · {1}").format(courier, eta_display)
		elif courier:
			sub = _("{0} · heading to your address").format(courier)
		elif eta_display:
			sub = eta_display[0].upper() + eta_display[1:]
		else:
			sub = _("Out with the courier")
		return _("Arriving today"), sub
	if key == "shipped":
		return _("Your order is on the way"), ""
	if key in ("packed", "delivery_note_drafted"):
		return (
			_("Preparing to ship"),
			_("Packing your items — tracking details will follow once dispatched"),
		)
	if key == "to_fulfil":
		placed_day = format_day_label(order.get("placed_on"))
		confirmed_prefix = _("Confirmed {0}").format(placed_day) if placed_day else _("Confirmed")
		sub = (
			_("{0} · You can cancel before preparation starts").format(confirmed_prefix)
			if can_cancel
			else confirmed_prefix
		)
		return _("Preparing for pickup") if is_store_pickup else _("Preparing to ship"), sub
	if key == "confirmation_pending":
		sub = (
			_("We'll confirm your order shortly · You can cancel before preparation starts")
			if can_cancel
			else _("We've received your order and will confirm it shortly")
		)
		return _("Order placed"), sub
	return badge["label"], ""
