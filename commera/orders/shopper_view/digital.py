import frappe
from frappe import _, _lt
from frappe.utils.data import cstr

from commera.orders.shopper_view.labels import format_short_date

DIGITAL_LABELS = {
	"gift_card_unpaid": _lt("Order placed"),
	"gift_card_scheduled": _lt("Scheduled"),
	"gift_card_sending": _lt("Confirmed"),
	"gift_card_sent": _lt("Sent"),
	"gift_card_failed": _lt("Not sent"),
	"gift_card_disabled": _lt("Disabled"),
}


def read_digital_orders(orders: list[dict]) -> dict[str, dict]:
	names = [
		cstr(order["name"])
		for order in orders
		if order["items"] and all(item.get("is_gift_card") for item in order["items"])
	]
	if not names:
		return {}
	cards_by_order: dict[str, list] = {name: [] for name in names}
	for card in frappe.get_all(
		"Commera Gift Card",
		filters={"sales_order": ["in", names]},
		fields=["sales_order", "status", "send_on", "notification_sent_at", "notification_delivery_state"],
	):
		cards_by_order[cstr(card.sales_order)].append(card)
	return {name: describe_digital_order(cards) for name, cards in cards_by_order.items()}


def describe_digital_order(cards: list[dict]) -> dict:
	if not cards:
		return {"key": "gift_card_unpaid", "at": None}
	cards = [card for card in cards if card["status"] != "Disabled"]
	if not cards:
		return {"key": "gift_card_disabled", "at": None}
	if any(card["notification_delivery_state"] == "failed" for card in cards):
		return {"key": "gift_card_failed", "at": None}
	send_dates = [card["send_on"] for card in cards if card["status"] == "Scheduled" and card["send_on"]]
	if send_dates:
		return {"key": "gift_card_scheduled", "at": min(send_dates)}
	if all(
		card["notification_sent_at"] and card["notification_delivery_state"] != "queued" for card in cards
	):
		return {"key": "gift_card_sent", "at": None}
	return {"key": "gift_card_sending", "at": None}


def build_digital_headline(digital: dict) -> tuple[str, str]:
	key = digital["key"]
	if key == "gift_card_unpaid":
		return _("Order placed"), _("We will email it once your payment is confirmed")
	if key == "gift_card_failed":
		return _("We could not send your gift card"), _("Contact the store to get it sent again.")
	if key == "gift_card_disabled":
		return _("This gift card is no longer active"), ""
	if key == "gift_card_scheduled":
		return _("Order successful"), _("Sends on {0}").format(format_short_date(digital["at"]))
	return _("Order successful"), ""
