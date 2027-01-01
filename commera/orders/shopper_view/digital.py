from frappe import _, _lt

from commera.orders.digital import read_gift_card_states
from commera.orders.shopper_view.labels import format_short_date

DIGITAL_LABELS = {
	"gift_card_unpaid": _lt("Order placed"),
	"gift_card_scheduled": _lt("Scheduled"),
	"gift_card_sending": _lt("Confirmed"),
	"gift_card_sent": _lt("Sent"),
	"gift_card_failed": _lt("Not sent"),
	"gift_card_disabled": _lt("Disabled"),
}


def read_digital_orders(order_names: list[str]) -> dict[str, dict]:
	unissued = {"key": "gift_card_unpaid", "at": None}
	return {name: unissued for name in order_names} | read_gift_card_states(order_names)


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
	return _("Order successful"), _("Sent by email") if key == "gift_card_sent" else ""
