import frappe
from bwh_payments_core.engine.payment_request import refund_on_payment_entry

from commera.payment_gateways.connectors import PROFILE_DOCTYPE
from commera.plugin_events import on_payment_entry_submit


def on_submit(doc, method=None):
	# M-Pesa reversals happen in the Daraja portal and are recorded as manual Payment Entries.
	if not is_manual_refund_gateway(doc.get("mode_of_payment")):
		refund_on_payment_entry(doc)
	on_payment_entry_submit(doc)


def is_manual_refund_gateway(mode_of_payment: str | None) -> bool:
	if not mode_of_payment:
		return False
	return (
		frappe.get_cached_value(PROFILE_DOCTYPE, mode_of_payment, "gateway_settings")
		== "Mpesa Gateway Settings"
	)
