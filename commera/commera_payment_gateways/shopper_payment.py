import frappe
from bwh_payments_core.connectors.mpesa.gateway import format_mpesa_phone_for_display, mask_mpesa_phone
from bwh_payments_core.connectors.mpesa.results import MPESA_NO_DEBIT_REASONS
from bwh_payments_core.engine.payment_request import CLOSED_STATUSES
from frappe import _
from frappe.utils.data import flt

from commera.commera_payment_gateways.connectors import get_gateway_class
from commera.sdk.format import isolate_left_to_right, money

PAID_STATUSES = ("Paid", "Partially Refunded", "Refunded")


def get_checkout_payment(payment_request) -> dict:
	"""What the confirmation page shows about a gateway payment. Never the gateway's raw result text."""
	gateway_class = get_gateway_class(payment_request.gateway)
	collects_phone = bool(getattr(gateway_class, "collects_phone", False))
	receipt_label = getattr(gateway_class, "receipt_label", None)
	phone = format_mpesa_phone_for_display(payment_request.customer_phone) if collects_phone else None
	is_closed = payment_request.status in CLOSED_STATUSES
	status_reason_code = payment_request.get("status_reason_code")
	is_gc_shortfall = status_reason_code == "gift_card_shortfall"
	is_unplaced_wholesale = status_reason_code in ("wholesale_revoked", "quote_not_payable")
	reason_code = status_reason_code if (is_closed or is_gc_shortfall or is_unplaced_wholesale) else None
	has_receipt = bool(receipt_label) and payment_request.status in PAID_STATUSES
	message, detail = None, None
	if is_gc_shortfall:
		message = _("Your gift card balance changed before your payment was confirmed.")
		detail = _("Our team has been notified and will assist you with your payment.")
	elif is_unplaced_wholesale:
		message = _("This wholesale order could not be placed.")
		detail = _("Our team has been notified and will assist you with your payment.")
	elif collects_phone and is_closed:
		amount = money(flt(payment_request.amount), payment_request.currency_code)
		message, detail = get_payment_failure_copy(reason_code, phone, amount)
	return {
		"reviewed_version": frappe.cache.get_value(f"commera:prompt_review:{payment_request.name}")
		if collects_phone and is_closed
		else None,
		"collects_phone": collects_phone,
		"phone": phone,
		"amount": flt(payment_request.amount),
		"currency": payment_request.currency_code,
		"reason_code": reason_code,
		"message": message,
		"detail": detail,
		# The receipt can arrive after the poll settled the payment, so it may still be None when Paid.
		"receipt": (payment_request.gateway_transaction_ref or None) if has_receipt else None,
		"receipt_label": _(receipt_label) if has_receipt else None,
	}


def get_payment_failure_copy(reason_code: str | None, phone: str | None, amount: str) -> tuple[str, str]:
	"""The one place the failed-payment copy of a gateway that collects a phone lives."""
	phone = isolate_left_to_right(phone)
	unconfirmed = _(
		"M-Pesa did not confirm the payment in time. If money left your account, the store will contact you."
	)
	not_available = _("M-Pesa cannot take a payment of {0} from this account. Choose another payment method.")
	messages = {
		"phone_unreachable": _(
			"The prompt did not reach {0}. Make sure that the phone is on and has network, and that the number is correct."
		).format(phone),
		"cancelled_by_user": _("You cancelled the M-Pesa prompt."),
		"expired": _("The prompt on {0} expired before you entered your PIN.").format(phone),
		"wrong_pin": _("The M-Pesa PIN was not correct."),
		"insufficient_funds": _(
			"Your M-Pesa balance is too low to pay {0}. Add money, then send a new prompt."
		).format(amount),
		"subscriber_busy": _(
			"Another M-Pesa payment is open on {0}. Finish or cancel it, then send a new prompt."
		).format(phone),
		"duplicate_request": _(
			"You sent a prompt for this amount less than 2 minutes ago. Wait 2 minutes, then send a new prompt."
		),
		"prompt_not_sent": _("M-Pesa could not send the prompt. Wait 1 minute, then try again."),
		"account_locked": _(
			"Your M-Pesa account is locked. Contact Safaricom, or choose another payment method."
		),
		"amount_below_minimum": not_available.format(amount),
		"amount_above_maximum": not_available.format(amount),
		"daily_limit_exceeded": not_available.format(amount),
		"unconfirmed": unconfirmed,
		"paid_late": unconfirmed,
		"merchant_setup": _(
			"M-Pesa is not available for this store right now. Choose another payment method."
		),
	}
	message = messages.get(reason_code) or _("M-Pesa did not complete the payment.")
	if reason_code in MPESA_NO_DEBIT_REASONS:
		return message, _("No money was taken. Your cart is still saved.")
	return message, _("Your cart is still saved.")


def get_order_gateway_details(sales_orders: list[str]) -> dict[str, dict]:
	"""The latest settled gateway status and any shopper-facing receipt. Card ids stay hidden."""
	if not sales_orders:
		return {}
	requests = frappe.get_all(
		"Gateway Payment Request",
		filters={
			"ref_doctype": "Sales Order",
			"ref_docname": ("in", sales_orders),
			"status": ("in", PAID_STATUSES),
		},
		fields=["ref_docname", "gateway", "status", "gateway_transaction_ref", "customer_phone"],
		order_by="creation desc",
	)
	details = {}
	for request in requests:
		info = details.setdefault(request.ref_docname, {"status": request.status})
		if "receipt_label" in info:
			continue
		gateway_class = get_gateway_class(request.gateway)
		receipt_label = getattr(gateway_class, "receipt_label", None)
		if not receipt_label:
			continue
		info.update(
			{
				"receipt": request.gateway_transaction_ref or None,
				"receipt_label": _(receipt_label),
				"paid_from": mask_mpesa_phone(request.customer_phone)
				if getattr(gateway_class, "collects_phone", False)
				else None,
			}
		)
	return details
