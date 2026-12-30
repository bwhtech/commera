import frappe
from frappe import _
from frappe.utils.data import cstr, flt

from commera.abandoned_checkout.tracker import record_checkout_activity
from commera.checkout.addresses import save_guest_cart, save_quotation_address
from commera.checkout.approval import (
	REVIEWED_CHECKOUT_FIELD,
	get_checkout_version,
	get_cod_total_key,
	validate_checkout_version,
)
from commera.checkout.cod import COD_PAYMENT_MODE, is_cod
from commera.checkout.delivery import get_cart_shipping_options
from commera.checkout.gateways import get_checkout_payment_methods
from commera.checkout.guest import is_guest, validate_guest_checkout_enabled
from commera.checkout.payments import open_checkout, resolve_checkout_payment
from commera.checkout.quotation import get_open_cart_quotation_meta
from commera.checkout.refusals import CheckoutPriceChangedError
from commera.checkout.review import drop_refused_gift_cards, keep_refreshed_gift_cards
from commera.checkout.session import (
	_generate_quotation_for_cart,
	cart_needs_refresh,
	checkout_payment_start_lock,
	checkout_write_lock_by_name,
	get_checkout_cart,
	get_open_gateway_payment_request,
	get_quotation_for_cart,
	rebuild_changed_checkout,
	save_locked_delivery_option,
)
from commera.checkout.totals import get_priced_checkout_summary
from commera.commera_payment_gateways.connectors import is_phone_collected
from commera.customers.addresses import is_shoppers_address
from commera.customers.party import get_user_email
from commera.gift_cards.checkout import has_gift_card_items, is_digital_only_doc
from commera.orders.packages import payable_total
from commera.sdk.cart import get_open_cart_quotation
from commera.sdk.lines import LineProducts
from commera.sdk.types import (
	CheckoutResult,
	CheckoutState,
	PaymentMethod,
	PaymentSession,
	PickupLocation,
	ShippingOption,
	ShippingOptions,
)
from commera.shipping.pickup import get_directions_url, get_pickup_addresses, get_pickup_warehouses
from commera.taxes.business import get_billing_identity_input

__all__ = [
	"complete",
	"get",
	"list_payment_methods",
	"list_pickup_locations",
	"list_shipping_options",
	"refresh",
	"set_addresses",
	"set_shipping_option",
	"set_store_pickup",
	"start_payment",
]

ADDRESS_FIELDS = (
	"address_title",
	"address_line1",
	"address_line2",
	"city",
	"state",
	"pincode",
	"country",
	"phone",
)
CHECKOUT_ADDRESS_KEYS = {
	"address_line1": "full_address",
	"address_line2": "landmark",
	"city": "city",
	"state": "state",
	"pincode": "po_box",
	"country": "country",
	"phone": "phone_number",
	"first_name": "first_name",
	"last_name": "last_name",
}
NO_OPTIONS_REASONS = ("digital_only", "store_pickup", "connector_missing", "address_missing", "unavailable")


def get() -> CheckoutState | None:
	quotation = get_open_checkout()
	return get_checkout_state(quotation) if quotation else None


def refresh() -> CheckoutState | None:
	quotation = get_open_checkout()
	if not quotation or rebuild_changed_checkout(quotation) == "empty":
		return None
	if not is_guest():
		record_checkout_activity(email=quotation.contact_email, quotation=quotation)
	return get_checkout_state(quotation)


def set_addresses(
	billing_address: dict | str,
	shipping_address: dict | str | None = None,
	email: str | None = None,
	business: dict | None = None,
) -> CheckoutState:
	"""`business` is {"name", "tax_id"} for an invoice in the buyer's company name; None bills a person."""
	email = get_checkout_email(email)
	address = {
		"is_store_pickup": False,
		"billing_address": get_address_input(billing_address, email),
		"shipping_same_as_billing": shipping_address is None,
		"billing_identity": get_business_input(business),
	}
	if shipping_address is not None:
		address["shipping_address"] = get_address_input(shipping_address, email)
	return save_checkout_address(address, email)


def set_store_pickup(warehouse: str, email: str | None = None, business: dict | None = None) -> CheckoutState:
	email = get_checkout_email(email)
	address = {
		"is_store_pickup": True,
		"store_pickup_warehouse": cstr(warehouse),
		"billing_address": {"email": email},
		"billing_identity": get_business_input(business),
	}
	return save_checkout_address(address, email)


def get_business_input(business: dict | str | None) -> dict | None:
	business = frappe.parse_json(business) if isinstance(business, str) else business
	if not business:
		return None
	if not isinstance(business, dict):
		frappe.throw(_("Send business details as an object with a name and a tax ID."))
	return {"name": cstr(business.get("name")), "tax_id": cstr(business.get("tax_id"))}


def list_pickup_locations() -> list[PickupLocation]:
	if not frappe.get_cached_value("Commera Settings", "Commera Settings", "store_pickup_enabled"):
		return []
	return [
		{
			"id": warehouse,
			"title": address.address_title or warehouse,
			**{
				fieldname: address.get(fieldname)
				for fieldname in ADDRESS_FIELDS
				if fieldname != "address_title"
			},
			"directions_url": get_directions_url(address.custom_store_location) or None,
		}
		for warehouse, address in get_pickup_addresses(get_pickup_warehouses()).items()
	]


def save_checkout_address(address: dict, email: str | None) -> CheckoutState:
	if meta := get_open_cart_quotation_meta(["name"]):
		with checkout_write_lock_by_name(meta.name) as quotation:
			if is_guest():
				quotation = save_guest_cart(
					{},
					email,
					defer_save=True,
					billing_address=address.get("billing_address"),
					existing_quotation=quotation,
				)
			else:
				quotation = get_quotation_for_cart(get_checkout_cart({}), quotation, defer_save=True)
			save_quotation_address(quotation, address, guarded=True, include_response=False)
			return get_checkout_state(quotation)

	if is_guest():
		quotation = save_guest_cart(
			{},
			email,
			defer_save=True,
			billing_address=address.get("billing_address"),
		)
	else:
		quotation = _generate_quotation_for_cart({}, defer_save=True)
	save_quotation_address(quotation, address, include_response=False)
	return get_checkout_state(quotation)


def get_checkout_email(email: str | None) -> str | None:
	return (cstr(email).strip() or None) if is_guest() else get_user_email()


def get_address_input(address: dict | str, email: str | None) -> dict:
	if isinstance(address, str):
		if not is_guest() and not is_shoppers_address(address):
			frappe.throw(_("Address {0} not found").format(address), frappe.DoesNotExistError)
		return {"is_saved": True, "address_id": address, "email": email}
	if not isinstance(address, dict):
		frappe.throw(_("Send an address as an object or as the name of a saved address."))
	return {
		**{checkout_key: address.get(fieldname) for fieldname, checkout_key in CHECKOUT_ADDRESS_KEYS.items()},
		"email": email,
	}


def list_shipping_options() -> ShippingOptions:
	quotation = get_open_checkout()
	if not quotation:
		return {"options": [], "selected": None, "reason": "address_missing"}
	result = get_cart_shipping_options(quotation)
	return {
		"options": [get_shipping_option(option) for option in result["options"]],
		"selected": result.get("selected") or None,
		"reason": next((reason for reason in NO_OPTIONS_REASONS if result.get(reason)), None),
	}


def get_shipping_option(option: dict) -> ShippingOption:
	return {
		"id": option["title"],
		"title": option["title"],
		"description": option.get("description") or None,
		"provider": option.get("provider"),
		"amount": flt(option["amount"]),
		"original_amount": flt(option["original_amount"]) if option.get("original_amount") else None,
		"is_free": not flt(option["amount"]),
		"min_delivery_date": option.get("min_delivery_date"),
		"max_delivery_date": option.get("max_delivery_date"),
		"phone_required": bool(option.get("phone_required")),
	}


def set_shipping_option(option_id: str | None) -> CheckoutState:
	if is_guest():
		validate_guest_checkout_enabled()
	meta = get_open_cart_quotation_meta(["name"])
	if not meta:
		frappe.throw(_("Enter your address first."), frappe.DoesNotExistError)
	with checkout_write_lock_by_name(meta.name) as quotation:
		if cart_needs_refresh(quotation):
			get_quotation_for_cart(get_checkout_cart({}), quotation)
		save_locked_delivery_option(quotation, cstr(option_id) or None, include_response=False)
		return get_checkout_state(quotation)


def list_payment_methods() -> list[PaymentMethod]:
	from commera.plugins.hooks import get_handlers

	quotation = None
	if not get_handlers("commera_hooks", "payment_methods") and is_guest():
		quotation = get_open_cart_quotation_meta(
			[
				"name",
				"currency",
				"grand_total",
				"rounded_total",
				"disable_rounded_total",
				"rounding_adjustment",
				"custom_is_store_pickup",
				"custom_delivery_option",
				"shipping_address_name",
				"commera_contains_gift_card",
				"commera_digital_only",
				"commera_gift_card_amount",
				"commera_gift_card_allocations",
			]
		)
	else:
		quotation = get_open_checkout()
	if quotation and (
		payable_total(quotation) == 0
		or flt(quotation.get("commera_gift_card_amount")) >= payable_total(quotation)
	):
		# A shipping rule or fee may have changed since the cart was saved.
		if not quotation.get("doctype"):
			quotation = get_open_checkout()
		if quotation and get_priced_checkout_summary(quotation)["amount_due"] == 0:
			return []
	return [
		{
			"id": payment_method,
			"title": _("Cash on Delivery") if is_cod(payment_method) else _(payment_method),
			"is_cash_on_delivery": is_cod(payment_method),
			"collects_phone": not is_cod(payment_method) and is_phone_collected(payment_method),
		}
		for payment_method in get_checkout_payment_methods(quotation)
	]


def start_payment(
	payment_method: str = "",
	expected_total: float | None = None,
	expected_version: str | None = None,
	payment_phone: str | None = None,
) -> PaymentSession:
	"""`expected_version` is the checkout version the buyer reviewed; any change since is refused.
	`payment_phone` is the number to charge when the method collects a phone, such as M-Pesa."""
	quotation = get_checkout_quotation()
	with checkout_payment_start_lock(quotation) as requests:
		if cart_needs_refresh(quotation):
			frappe.throw(
				_("Your cart has changed. Please choose your delivery again before placing your order."),
				title=_("Cart Changed"),
				exc=CheckoutPriceChangedError,
			)
		drop_refused_gift_cards(quotation, persist=not requests)
		with keep_refreshed_gift_cards(quotation):
			validate_checkout_version(quotation, expected_version)
		session = open_checkout(
			quotation,
			cstr(payment_method),
			quotation.custom_delivery_option,
			expected_total,
			is_reviewed=expected_version is not None,
			payment_phone=cstr(payment_phone).strip() or None,
			pending_requests=requests,
		)
	return {"redirect_url": session["order_url"], "reference_id": quotation.name}


def complete(reference_id: str | None = None) -> CheckoutResult:
	reference_id = cstr(reference_id) or get_checkout_quotation().name
	result = resolve_checkout_payment(reference_id, get_payment_mode(reference_id))
	order = None
	if result.get("order_link"):
		order = {
			"name": result["order_name"],
			"link": result["order_link"],
			"grand_total": flt(result["grand_total"]),
			"currency": result["currency"],
		}
	return {
		"status": result["status"],
		"order": order,
		"gateway": result.get("gateway"),
		"payment": result.get("payment"),
	}


def get_payment_mode(reference_id: str) -> str | None:
	if get_open_gateway_payment_request(reference_id):
		return None
	if frappe.cache.get_value(get_cod_total_key(reference_id)) is not None:
		return COD_PAYMENT_MODE
	# A reviewed start keeps its marker on the quotation, so a lost cache key still finds cash on delivery.
	if frappe.db.get_value("Quotation", reference_id, REVIEWED_CHECKOUT_FIELD):
		return COD_PAYMENT_MODE
	return None


def get_open_checkout():
	if is_guest():
		validate_guest_checkout_enabled()
	return get_open_cart_quotation()


def get_checkout_quotation():
	quotation = get_open_checkout()
	if not quotation:
		frappe.throw(_("Enter your address first."), frappe.DoesNotExistError)
	return quotation


def get_checkout_state(quotation) -> CheckoutState:
	address_names = [name for name in (quotation.customer_address, quotation.shipping_address_name) if name]
	addresses = {}
	if address_names:
		addresses = {
			address.name: address
			for address in frappe.get_all(
				"Address", filters={"name": ("in", address_names)}, fields=["name", *ADDRESS_FIELDS]
			)
		}
	summary = get_priced_checkout_summary(quotation)
	return {
		"cart": quotation.name,
		"version": get_checkout_version(quotation, addresses=addresses),
		"currency": quotation.currency,
		"items": get_checkout_lines(quotation.items),
		"email": quotation.contact_email,
		"billing_address": addresses.get(quotation.customer_address),
		"shipping_address": addresses.get(quotation.shipping_address_name),
		"is_store_pickup": bool(quotation.custom_is_store_pickup),
		"store": quotation.custom_store or None,
		"shipping_option": quotation.custom_delivery_option or None,
		"business": get_billing_identity_input(quotation),
		"summary": summary,
		"applied_gift_cards": summary["applied_gift_cards"],
		"gift_card_total": summary["gift_card_total"],
		"amount_due": summary["amount_due"],
		"digital_only": is_digital_only_doc(quotation),
		"contains_gift_card": has_gift_card_items(quotation),
		"dropped_gift_cards": list(quotation.flags.get("dropped_gift_cards") or []),
		"po_no": quotation.get("commera_b2b_po_no") or None,
	}


def get_checkout_lines(items) -> list[dict]:
	products = LineProducts([row.item_code for row in items])
	return [
		{
			"item_code": row.item_code,
			"title": products.get_title(row.item_code, row.item_name),
			"qty": flt(row.qty),
		}
		for row in items
	]
