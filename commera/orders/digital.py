import frappe
from frappe.utils.data import cstr

from commera.gift_cards.checkout import is_digital_only_doc


def needs_shipping(order) -> bool:
	"""False when nothing on the order leaves the store. `order` is a document, or a row with `commera_digital_only`."""
	return not is_digital_only_doc(order)


def pick_digital_names(orders) -> list[str]:
	return [cstr(order.name) for order in orders if not needs_shipping(order)]


def read_gift_card_states(order_names: list[str]) -> dict[str, dict]:
	"""How far the gift cards bought on each order have got. An order with none issued is left out."""
	if not order_names:
		return {}
	cards_by_order: dict[str, list] = {}
	for card in frappe.get_all(
		"Commera Gift Card",
		# A refund paid out as a new card also carries the order, but no order line.
		filters={"sales_order": ["in", order_names], "sales_order_item": ["is", "set"]},
		fields=["sales_order", "status", "send_on", "notification_sent_at", "notification_delivery_state"],
	):
		cards_by_order.setdefault(cstr(card.sales_order), []).append(card)
	return {name: describe_gift_cards(cards) for name, cards in cards_by_order.items()}


def describe_gift_cards(cards: list[dict]) -> dict:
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
