import json
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.utils.data import cint, get_system_timezone

from commera.localization.markets import StorefrontMarkets, get_default_currency

MPESA_CURRENCY = "KES"


def get_mpesa_readiness() -> list[dict]:
	"""Store settings that stop M-Pesa from taking payments. Warnings only, nothing is blocked."""
	warnings = []
	if cint(frappe.db.get_single_value("Global Defaults", "disable_rounded_total")):
		warnings.append(
			{"title": _("Turn on rounded totals."), "description": _("M-Pesa takes whole shillings only.")}
		)
	if not has_market_in_currency(MPESA_CURRENCY):
		warnings.append(
			{"title": _("Add a market that sells in KES."), "description": _("M-Pesa takes only KES.")}
		)
	return warnings


def has_market_in_currency(currency: str) -> bool:
	default_currency = get_default_currency()
	return any((market.currency or default_currency) == currency for market in StorefrontMarkets.load().all)


def get_gateway_activity(gateway: str) -> dict:
	"""When the gateway last called back, and a Desk link to its failed Integration Requests."""
	webhook_service = f"{gateway} Webhook"
	last_callback_at = frappe.db.get_value(
		"Integration Request",
		{"integration_request_service": webhook_service},
		"creation",
		order_by="creation desc",
	)
	filters = {
		"integration_request_service": json.dumps(["in", [gateway, webhook_service]]),
		"status": "Failed",
	}
	return {
		# With its offset, so the browser does not read the site's time as its own.
		"last_callback_at": last_callback_at
		and last_callback_at.replace(tzinfo=ZoneInfo(get_system_timezone())).isoformat(),
		"logs_url": f"/app/integration-request?{urlencode(filters)}",
	}
