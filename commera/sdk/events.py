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
	webhook_handler: str = "commera.webhooks.deliver",
	notification_handler: str = "commera.notifications.send",
) -> dict[str, list[str]]:
	notification_set = set(NOTIFICATION_EVENTS)
	return {
		event: [webhook_handler, *([notification_handler] if event in notification_set else [])]
		for event in WEBHOOK_EVENTS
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
