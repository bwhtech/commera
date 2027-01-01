from frappe import _
from frappe.utils.data import cstr

from commera.orders.shopper_view.digital import DIGITAL_LABELS
from commera.orders.shopper_view.pickup import describe_pickup_stage


def resolve_customer_stage(order: dict, sig: dict) -> dict:
	stage = resolve_stage(order, sig)
	return describe_pickup_stage(stage) if sig.get("is_store_pickup") else stage


def resolve_stage(order: dict, sig: dict) -> dict:
	stage_key = order["stage"]["key"]
	if stage_key == "cancelled":
		return {"key": "cancelled", "label": _("Cancelled")}
	if stage_key == "returned":
		return {"key": "returned", "label": _("Returned")}
	if stage_key == "Closed" and sig.get("is_refunded"):
		return {"key": "refunded", "label": _("Refunded")}
	if sig.get("digital") and stage_key != "confirmation_pending":
		key = sig["digital"]["key"]
		return {"key": key, "label": cstr(DIGITAL_LABELS[key])}
	if sig.get("held"):
		return {"key": "on_hold", "label": _("On hold")}
	if stage_key == "delivered":
		return {"key": "delivered", "label": _("Delivered")}
	if stage_key == "partly_fulfilled":
		if sig.get("delivered_count", 0) > 0:
			return {"key": "partly_delivered", "label": _("Partly delivered")}
		return {"key": "partly_fulfilled", "label": _("Partly shipped")}
	if stage_key in ("shipped", "fulfilled"):
		if sig.get("out_for_delivery"):
			return {"key": "out_for_delivery", "label": _("Out for delivery")}
		return {"key": "shipped", "label": _("In transit")}
	if stage_key == "packed":
		return {"key": "packed", "label": _("Packed")}
	if stage_key == "delivery_note_drafted":
		return {"key": "delivery_note_drafted", "label": _("Preparing")}
	if stage_key == "to_fulfil":
		return {"key": "to_fulfil", "label": _("Preparing")}
	if stage_key == "confirmation_pending":
		return {"key": "confirmation_pending", "label": _("Order placed")}
	return order["stage"]


def resolve_bucket(badge_key: str) -> str:
	if badge_key in ("on_hold", "gift_card_failed"):
		return "attention"
	if badge_key in ("delivered", "partially_returned", "gift_card_sent"):
		return "delivered"
	if badge_key in ("cancelled", "returned", "refunded", "gift_card_disabled"):
		return "closed"
	return "active"
