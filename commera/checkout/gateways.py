"""The payment methods a cart can use, and what a gateway is told about it."""

from math import ceil

import frappe
from bwh_payments_core.connectors.mpesa.gateway import (
	format_mpesa_phone,
	format_mpesa_phone_for_display,
	normalize_mpesa_phone,
)
from bwh_payments_core.currency import to_minor_units
from frappe import _
from frappe.utils import validate_email_address
from frappe.utils.data import cstr

from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.delivery import is_delivery_unavailable
from commera.checkout.plugin_hooks import filter_payment_methods
from commera.checkout.refusals import refuse_payment
from commera.commera_payment_gateways.connectors import (
	PROFILE_DOCTYPE,
	get_available_payment_modes,
	get_payment_modes_for_currency,
	resolve_payment_mode,
)
from commera.customers.addresses import is_party_address
from commera.gift_cards.redemption import get_cod_refusal_reason
from commera.localization.market_prices import MarketPrices
from commera.sdk.format import isolate_left_to_right


class MpesaPromptLimitError(frappe.ValidationError):
	pass


MPESA_STK_RATE_LIMIT = 5
MPESA_STK_RATE_WINDOW_SECONDS = 10 * 60


def validate_mpesa_checkout(
	quotation, gateway: str, charge_amount: float, customer: dict, payment_phone: str | None = None
):
	if frappe.get_cached_value(PROFILE_DOCTYPE, gateway, "gateway_settings") != "Mpesa Gateway Settings":
		return
	if to_minor_units(charge_amount, quotation.currency) % 100 != 0:
		refuse_payment(
			_(
				"M-Pesa only accepts whole-shilling totals. Choose another payment method or contact the store."
			),
			quotation.name,
			gateway=gateway,
			amount=charge_amount,
		)
	customer["customer_phone"] = format_mpesa_phone(
		cstr(payment_phone).strip() or customer.get("customer_phone")
	)
	enforce_mpesa_phone_rate_limit(customer["customer_phone"])


def enforce_mpesa_phone_rate_limit(phone: str | None):
	"""Counted before the push, so parallel carts cannot send more prompts to one number."""
	msisdn = normalize_mpesa_phone(phone)
	if not msisdn:
		return
	key = frappe.cache.make_key(f"commera:mpesa_stk_limit:{msisdn}")
	count = frappe.cache.incrby(key, 1)
	if count == 1:
		frappe.cache.expire(key, MPESA_STK_RATE_WINDOW_SECONDS)
	if count > MPESA_STK_RATE_LIMIT:
		minutes = ceil(max(frappe.cache.ttl(key), 1) / 60)
		phone_display = isolate_left_to_right(format_mpesa_phone_for_display(msisdn))
		message = (
			_("You can send a new prompt to {0} in 1 minute.").format(phone_display)
			if minutes == 1
			else _("You can send a new prompt to {0} in {1} minutes.").format(phone_display, minutes)
		)
		frappe.throw(
			message,
			title=_("Too Many Requests"),
			exc=MpesaPromptLimitError,
		)


def get_checkout_payment_methods(quotation, strict: bool = False) -> list[str]:
	"""Gateways that can charge the cart's currency, and cash on delivery, which has no currency limit."""
	currency = quotation.currency if quotation else MarketPrices.current().currency
	payment_methods = get_payment_modes_for_currency(currency)
	if frappe.get_cached_value("Commera Settings", "Commera Settings", "cod_enabled") and not (
		quotation and get_cod_refusal_reason(quotation)
	):
		payment_methods.append(COD_PAYMENT_MODE)
	if not quotation:
		return payment_methods
	if is_delivery_unavailable(quotation):
		return []
	return filter_payment_methods(quotation, payment_methods, strict)


def choose_gateway(quotation, payment_mode: str, payment_methods: list[str]) -> str:
	gateway = resolve_payment_mode(payment_mode)
	if not gateway:
		refuse_payment(
			_("Please select a valid payment mode."),
			quotation.name,
			requested=payment_mode,
			available=get_available_payment_modes(),
		)
	if gateway not in payment_methods:
		refuse_payment(
			_("This payment method is not available for your order."),
			quotation.name,
			gateway=gateway,
			currency=quotation.currency,
		)
	return gateway


def create_payment_request(quotation, gateway: str, amount: float, customer: dict):
	return frappe.get_doc(
		{
			"doctype": "Gateway Payment Request",
			"gateway": gateway,
			"amount": amount,
			"currency_code": quotation.currency,
			"company": quotation.company,
			"ref_doctype": quotation.doctype,
			"ref_docname": quotation.name,
			"customer_ref": quotation.party_name,
			"customer_address": quotation.customer_address,
			**customer,
		}
	).insert(ignore_permissions=True)


def get_gateway_customer(quotation) -> dict:
	if quotation.custom_guest_cart_key:
		# The cart's contact may be an account the guest does not own, so only what they typed is sent.
		return {
			"customer_email": get_gateway_email(quotation.contact_email),
			"customer_phone": frappe.db.get_value("Address", quotation.customer_address, "phone"),
		}

	customer_contact = (
		frappe.db.get_value(
			"Contact",
			quotation.contact_person,
			["email_id", "first_name", "last_name"],
			as_dict=True,
		)
		or frappe._dict()
	)
	contact_phone = frappe.db.get_value(
		"Contact Phone",
		{"parent": quotation.contact_person, "parenttype": "Contact", "idx": 1},
		"phone",
	)
	address_phone = (
		frappe.db.get_value("Address", quotation.customer_address, "phone")
		if is_party_address(quotation.party_name, quotation.customer_address)
		else None
	)
	return {
		"customer_email": get_gateway_email(customer_contact.email_id),
		"customer_forenames": customer_contact.first_name,
		"customer_surname": customer_contact.last_name,
		"customer_phone": address_phone or contact_phone or quotation.contact_mobile,
	}


def get_gateway_email(contact_email: str | None) -> str | None:
	if valid_email := validate_email_address(contact_email or "", throw=False):
		return valid_email

	if frappe.session.user == "Guest":
		return None

	user_email = frappe.db.get_value("User", frappe.session.user, "email")
	return validate_email_address(user_email or "", throw=False) or None
