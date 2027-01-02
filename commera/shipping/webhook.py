import frappe
from frappe import _
from frappe.integrations.utils import create_request_log
from frappe.rate_limiter import rate_limit

from commera.shipping.providers import get_provider
from commera.shipping.shipment import apply_webhook_status

WEBHOOK_ACCEPTED = {"status": "ok"}


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=120, seconds=60, ip_based=True)
def handle():
	provider = frappe.request.args.get("provider")
	if not provider:
		return reject()

	profile = frappe.db.get_value(
		"Shipping Provider Profile", provider, ["name", "enabled", "provider_settings"], as_dict=True
	)
	if not profile or not profile.enabled:
		return reject()

	payload = frappe.request.get_data()
	# Lowercase names, as HTTP/2 sends them, so a provider reads one spelling.
	headers = {key.lower(): value for key, value in frappe.request.headers.items()}

	try:
		result = get_provider(profile.name).handle_webhook(payload, headers)
	except Exception:
		frappe.log_error(title=f"{provider} shipping webhook verification failed")
		log_webhook(provider, status="Failed")
		return reject()

	if not result:
		log_webhook(provider, status="Completed")
		return WEBHOOK_ACCEPTED

	awb = result.get("awb")
	status = result.get("status")
	event_id = result.get("event_id")

	if not (awb and status):
		log_webhook(
			provider, event_id=event_id, status="Failed", error="Missing awb or status in webhook payload"
		)
		return WEBHOOK_ACCEPTED

	shipment_name = frappe.db.get_value("Shipment", {"awb_number": awb, "docstatus": 1}, "name")
	if not shipment_name:
		log_webhook(
			provider,
			awb=awb,
			event_id=event_id,
			status="Failed",
			error=f"No submitted Shipment found with AWB {awb}",
		)
		return WEBHOOK_ACCEPTED

	shipment = frappe.get_doc("Shipment", shipment_name)
	if shipment.custom_shipping_provider != provider:
		mismatch = f"URL provider: {provider}, shipment provider: {shipment.custom_shipping_provider}"
		frappe.log_error(
			title=f"{provider} shipping webhook provider mismatch",
			message=mismatch,
		)
		log_webhook(provider, awb=awb, event_id=event_id, status="Failed", error=mismatch)
		return reject()

	apply_status_as_administrator(
		shipment, status, event_id, result.get("events"), result.get("provider_status")
	)
	log_webhook(provider, awb=awb, event_id=event_id, status="Completed")
	return WEBHOOK_ACCEPTED


def apply_status_as_administrator(
	shipment,
	status: str,
	event_id: str | None,
	events: list | None,
	provider_status: str | None = None,
):
	session_user = frappe.session.user
	try:
		frappe.set_user("Administrator")  # nosemgrep: security.frappe-setuser
		apply_webhook_status(
			shipment, status, event_id=event_id, events=events, provider_status=provider_status
		)
	finally:
		frappe.set_user(session_user)  # nosemgrep: security.frappe-setuser


def reject() -> dict:
	frappe.local.message_log = []
	frappe.local.response["http_status_code"] = 400
	return {"status": "error", "message": _("Webhook could not be verified")}


def log_webhook(
	provider: str,
	awb: str | None = None,
	event_id: str | None = None,
	status: str = "Queued",
	error: str | None = None,
):
	create_request_log(
		{"provider": provider, "awb": awb, "event_id": event_id},
		service_name=f"{provider} Shipping Webhook",
		status=status,
		error=error,
		reference_doctype="Shipment",
	)
