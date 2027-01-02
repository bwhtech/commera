import frappe
from frappe import _
from frappe.utils.data import cstr, flt

from commera.api.storefront import rate_limited_guest_api
from commera.platform.db import retry_on_deadlock
from commera.sdk import checkout
from commera.sdk.types import (
	CheckoutResult,
	CheckoutState,
	PaymentMethod,
	PaymentSession,
	PickupLocation,
	ShippingOptions,
)


@rate_limited_guest_api("GET", limit=1200, seconds=60 * 60)
def get() -> CheckoutState | None:
	from commera.checkout.quotation import get_open_cart_quotation_meta
	from commera.plugins.hooks import get_handlers
	from commera.storefront.cache import cached_checkout_response, is_cache_enabled

	if not is_cache_enabled() or get_handlers("commera_hooks", "cart_fees"):
		return checkout.get()

	meta = get_open_cart_quotation_meta(["name", "modified", "commera_gift_card_allocations"])
	if not meta:
		return None

	# Gift card balances can drift externally, so bypass cached checkout responses while cards are applied.
	if meta.commera_gift_card_allocations:
		return checkout.get()

	return cached_checkout_response(
		meta.name,
		str(meta.modified),
		lambda: checkout.get_checkout_state(frappe.get_doc("Quotation", meta.name)),
		endpoint="commera.api.storefront.checkout.get",
	)


@rate_limited_guest_api("POST", limit=300, seconds=60 * 60)
@retry_on_deadlock
def refresh() -> CheckoutState | None:
	return checkout.refresh()


@rate_limited_guest_api("POST", limit=100, seconds=60 * 60)
@retry_on_deadlock
def set_addresses(
	billing_address: dict | str,
	shipping_address: dict | str | None = None,
	email: str | None = None,
	business: dict | str | None = None,
) -> CheckoutState:
	return checkout.set_addresses(
		get_address(billing_address),
		get_address(shipping_address) if shipping_address else None,
		email,
		business=business,
	)


def get_address(address: dict | str) -> dict | str:
	from commera.platform.validation import parse_json_arg

	if isinstance(address, str) and address.lstrip().startswith("{"):
		address = parse_json_arg(address, dict, _("Address"))
	if not isinstance(address, dict | str):
		frappe.throw(_("Send an address as an object or as the name of a saved address."))
	return address


@rate_limited_guest_api("GET", limit=300, seconds=60 * 60)
def list_pickup_locations() -> list[PickupLocation]:
	from commera.storefront.cache import cached_guest_api

	return cached_guest_api(
		"checkout.list_pickup_locations",
		(),
		("shop", "stock"),
		checkout.list_pickup_locations,
		endpoint="commera.api.storefront.checkout.list_pickup_locations",
		ttl=180,
		include_locale=False,
	)


@rate_limited_guest_api("POST", limit=100, seconds=60 * 60)
@retry_on_deadlock
def set_store_pickup(
	warehouse: str, email: str | None = None, business: dict | str | None = None
) -> CheckoutState:
	return checkout.set_store_pickup(cstr(warehouse), email, business=business)


@rate_limited_guest_api("GET", limit=300, seconds=60 * 60)
def list_shipping_options() -> ShippingOptions:
	return checkout.list_shipping_options()


@rate_limited_guest_api("POST", limit=100, seconds=60 * 60)
@retry_on_deadlock
def set_shipping_option(option_id: str | None = None) -> CheckoutState:
	return checkout.set_shipping_option(cstr(option_id) or None)


@rate_limited_guest_api("GET", limit=1200, seconds=60 * 60)
def list_payment_methods() -> list[PaymentMethod]:
	from commera.checkout.guest import get_guest_cart_key, is_guest
	from commera.storefront.cache import cached_guest_api

	if is_guest() and not get_guest_cart_key():
		return cached_guest_api(
			"checkout.list_payment_methods",
			(),
			("shop",),
			checkout.list_payment_methods,
			endpoint="commera.api.storefront.checkout.list_payment_methods",
			ttl=180,
		)
	return checkout.list_payment_methods()


@rate_limited_guest_api("POST", limit=100, seconds=60 * 60)
@retry_on_deadlock
def start_payment(
	payment_method: str = "",
	expected_total: float | None = None,
	expected_version: str | None = None,
	payment_phone: str | None = None,
) -> PaymentSession:
	return checkout.start_payment(
		cstr(payment_method),
		None if expected_total in (None, "") else flt(expected_total),
		cstr(expected_version) or None,
		cstr(payment_phone) or None,
	)


@rate_limited_guest_api("POST", limit=100, seconds=60 * 60)
@retry_on_deadlock
def complete(reference_id: str | None = None) -> CheckoutResult:
	return checkout.complete(cstr(reference_id) or None)
