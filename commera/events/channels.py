"""The channels Commera delivers events through itself, beside the handlers of plugins."""

from typing import NamedTuple

import frappe

MANUAL_REFUND_EMAIL_FLAG = "email_manual_refund"
CANCELLATION_REFUND_KEY = "email_cancellation_refund"
EMAIL_ONLY_KEYS = (MANUAL_REFUND_EMAIL_FLAG, CANCELLATION_REFUND_KEY)


class Channel(NamedTuple):
	"""`wants` and `gave_up` are dotted paths, because each channel imports the delivery queue."""

	handler: str
	# Takes an event name. Without it, the channel gets every event the hook lists it for.
	wants: str | None = None
	# Takes an event id, once its delivery runs out of retries.
	gave_up: str | None = None
	own_lane: bool = False


WEBHOOKS = Channel(
	"commera.events.webhooks.deliver",
	wants="commera.events.webhooks.is_subscribed",
	gave_up="commera.events.webhooks.fail_event_logs",
)
PUSH = Channel("commera.events.push.send", wants="commera.events.push.is_subscribed", own_lane=True)
EMAILS = Channel("commera.emails.notifications.send", own_lane=True)
CHANNELS = {channel.handler: channel for channel in (WEBHOOKS, PUSH, EMAILS)}
# Each gets a lane of its own, so a webhook waiting on retries never holds back a customer email.
OWN_LANE_HANDLERS = tuple(channel.handler for channel in CHANNELS.values() if channel.own_lane)


def is_wanted(handler: str, event: str) -> bool:
	"""Whether to record a delivery for the handler. A plugin's own handler always gets one."""
	channel = CHANNELS.get(handler)
	return not channel or not channel.wants or frappe.get_attr(channel.wants)(event)


def report_given_up(handler: str, event_id: str):
	channel = CHANNELS.get(handler)
	if channel and channel.gave_up:
		frappe.get_attr(channel.gave_up)(event_id)
