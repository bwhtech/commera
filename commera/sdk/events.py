from dataclasses import dataclass
from datetime import datetime

# Canonical event catalog: webhook events first (in UI / DocType option order), then internal plugin-only events.
WEBHOOK_EVENTS: tuple[str, ...] = (
	"order_placed",
	"order_paid",
	"order_fulfilled",
	"order_shipment_dispatched",
	"order_delivered",
	"order_cancelled",
	"order_refunded",
	"order_returned",
	"order_updated",
	"product_updated",
	"inventory_changed",
	"collection_updated",
	"page_updated",
	"menu_updated",
	"gift_card_issued",
	"gift_card_updated",
	"gift_card_redeemed",
	"gift_card_credited",
	"gift_card_debited",
	"gift_card_disabled",
	"gift_card_expired",
)

INTERNAL_EVENTS: tuple[str, ...] = (
	"cart_created",
	"discount_used",
)

NOTIFICATION_EVENTS: tuple[str, ...] = (
	"order_placed",
	"order_cancelled",
	"order_shipment_dispatched",
	"order_delivered",
	"order_refunded",
	"order_returned",
)

PUSH_EVENTS: tuple[str, ...] = (
	"order_placed",
	"order_cancelled",
	"order_returned",
	"stock_low",
)

HANDLER_HOOKS = {
	"commera_events": (*WEBHOOK_EVENTS, *INTERNAL_EVENTS),
	"commera_hooks": (
		"validate_cart",
		"validate_discount_code",
		"cart_fees",
		"delivery_options",
		"payment_methods",
		"shipping_providers",
		"payment_connectors",
		"translatable_resources",
	),
}


def build_commera_events_hook(
	webhook_handler: str = "commera.events.webhooks.deliver",
	notification_handler: str = "commera.emails.notifications.send",
	push_handler: str = "commera.events.push.send",
) -> dict[str, list[str]]:
	handler_events = (
		(webhook_handler, WEBHOOK_EVENTS),
		(notification_handler, NOTIFICATION_EVENTS),
		(push_handler, PUSH_EVENTS),
	)
	return {
		event: [handler for handler, events in handler_events if event in events]
		for event in dict.fromkeys((*WEBHOOK_EVENTS, *PUSH_EVENTS))
	}


@dataclass(frozen=True)
class CommeraEvent:
	"""What a plugin's async commera_events handler receives. Delivery is at least once: dedupe on `id`."""

	id: str
	name: str
	reference_doctype: str
	reference_name: str
	data: dict
	created_at: datetime
