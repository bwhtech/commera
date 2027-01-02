"""The delivery options a cart can choose from, quoted for its parcels and address."""

import frappe
from frappe import _
from frappe.utils.data import cstr, flt

from commera.checkout.plugin_hooks import apply_delivery_option_hooks
from commera.checkout.refusals import CheckoutPriceChangedError
from commera.discounts.shipping import apply_shipping_discounts
from commera.gift_cards.checkout import (
	get_shippable_base_net_total,
	get_shippable_items,
	get_shippable_net_total,
	is_digital_only_doc,
)
from commera.shipping.base_class import RateItem
from commera.shipping.coverage import get_store_shipping_rule, ships_to_address
from commera.shipping.item_specs import get_parcel_dimensions, get_shipping_specs
from commera.shipping.pricing import UnpriceableDeliveryOptionError, has_delivery_options, quote_services
from commera.shipping.pricing import get_charge_amount as get_option_charge_amount
from commera.shipping.utils import get_address_payload

DEFAULT_ITEM_WEIGHT_KG = 0.5


def get_cart_shipping_options(quotation) -> dict:
	if not quotation or not quotation.items:
		return {"options": []}
	if is_digital_only_doc(quotation):
		return {"options": [], "digital_only": True}
	if quotation.custom_is_store_pickup:
		return {"options": [], "store_pickup": True}
	if not has_delivery_options():
		if is_delivery_unavailable(quotation):
			return {"options": [], "unavailable": True}
		return {"options": [], "connector_missing": True}
	if not quotation.shipping_address_name:
		return {"options": [], "address_missing": True}

	try:
		options = get_delivery_options(quotation)
	except Exception:
		frappe.log_error(
			title="Shipping options could not be quoted",
			reference_doctype="Quotation",
			reference_name=quotation.name,
		)
		return {"options": [], "unavailable": True}

	if not options and is_delivery_unavailable(quotation):
		return {"options": [], "unavailable": True}
	return {"options": options, "selected": quotation.custom_delivery_option}


def is_delivery_unavailable(quotation) -> bool:
	"""No delivery option is chosen, and the store's Shipping Rule does not deliver to the shipping address."""
	if quotation.custom_is_store_pickup or quotation.custom_delivery_option or is_digital_only_doc(quotation):
		return False
	shipping_rule = get_store_shipping_rule()
	return bool(shipping_rule) and not ships_to_address(quotation, shipping_rule)


def get_delivery_options(quotation) -> list[dict]:
	return get_offered_options(quotation, get_quoted_options(quotation), strict=False)


def get_offered_options(quotation, options: list[dict], *, strict: bool) -> list[dict]:
	"""What the shopper pays for each quoted option, after plugins and then shipping discounts."""
	return apply_shipping_discounts(quotation, apply_delivery_option_hooks(quotation, options, strict))


def get_repriced_option(quotation) -> dict | None:
	"""The option the cart has, at today's price. None when a plugin no longer offers it."""
	options = get_quoted_options(quotation)
	if not any(option["title"] == quotation.custom_delivery_option for option in options):
		# No longer quotable for this address, so fall back to its stored price rather than lose the charge.
		try:
			amount = get_option_charge_amount(
				quotation.custom_delivery_option,
				get_cart_context(quotation),
				# Before its shipping discount, which the hooks below take off again.
				quoted_amount=flt(quotation.custom_delivery_charge) + flt(quotation.custom_shipping_discount),
				shipping_rule=get_store_shipping_rule(),
			)
		except UnpriceableDeliveryOptionError as error:
			frappe.log_error(
				title=f"Unpriceable delivery option: {quotation.custom_delivery_option}"[:140],
				message=str(error),
				reference_doctype="Quotation",
				reference_name=quotation.name,
			)
			frappe.throw(
				_("Delivery option {0} is no longer available for your address. Please choose another delivery option.").format(
					quotation.custom_delivery_option
				),
				title=_("Delivery Option Changed"),
				exc=CheckoutPriceChangedError,
			)
		options = [
			*options,
			{
				"title": quotation.custom_delivery_option,
				"amount": amount,
				"provider": quotation.custom_shipping_provider,
				"service_code": quotation.custom_shipping_service_code,
			},
		]
	options = get_offered_options(quotation, options, strict=bool(quotation.flags.strict_plugin_fees))
	return next((option for option in options if option["title"] == quotation.custom_delivery_option), None)


def get_quoted_options(quotation) -> list[dict]:
	"""Live-quote every enabled delivery option for this cart.

	No origin is passed: one shared origin drops every option to its backup charge across countries.
	"""
	return quote_services(
		None,
		get_address_payload(quotation.shipping_address_name),
		get_cart_parcels(quotation),
		get_cart_context(quotation),
		cod=False,
		shipping_rule=get_store_shipping_rule(),
	)


def copy_delivery_option_to_order(quotation_name: str, sales_order) -> None:
	"""Carry the paid-for delivery choice onto the Sales Order, so fulfilment books that exact service."""
	choice = frappe.db.get_value(
		"Quotation",
		quotation_name,
		[
			"custom_delivery_option",
			"custom_delivery_charge",
			"custom_shipping_provider",
			"custom_shipping_service_code",
		],
		as_dict=True,
	)
	if not (choice and choice.custom_delivery_option):
		return

	sales_order.custom_delivery_option = choice.custom_delivery_option
	sales_order.custom_delivery_charge = flt(choice.custom_delivery_charge)
	sales_order.custom_shipping_provider = choice.custom_shipping_provider
	sales_order.custom_shipping_service_code = choice.custom_shipping_service_code


def get_cart_context(quotation) -> dict:
	items = get_cart_items(quotation)
	customer = quotation.party_name if quotation.quotation_to == "Customer" else None
	base_net_total = get_shippable_base_net_total(quotation)
	net_total = get_shippable_net_total(quotation)
	return {
		"currency": quotation.currency,
		"conversion_rate": flt(quotation.conversion_rate) or 1.0,
		"base_net_total": base_net_total,
		"net_total": net_total,
		"grand_total": flt(quotation.grand_total),
		"discount_amount": flt(quotation.discount_amount),
		"weight": get_items_weight(items),
		"declared_value": net_total,
		"items": items,
		"customer": customer,
		"customer_group": frappe.get_cached_value("Customer", customer, "customer_group")
		if customer
		else None,
		"locale": frappe.local.lang,
	}


def get_items_weight(items: list[RateItem]) -> float:
	return flt(sum(item.qty * (item.weight or DEFAULT_ITEM_WEIGHT_KG) for item in items), 3)


def get_cart_items(quotation, specs: dict | None = None) -> list[RateItem]:
	shippable = get_shippable_items(quotation)
	if not shippable:
		return []
	specs = specs if specs is not None else get_cart_specs(quotation)
	return [get_rate_item(item, specs.get(cstr(item.item_code))) for item in shippable]


def get_cart_specs(quotation) -> dict[str, dict]:
	return get_shipping_specs({cstr(item.item_code) for item in get_shippable_items(quotation)})


def get_rate_item(item, specs) -> RateItem:
	return RateItem(
		item_code=item.item_code,
		item_name=cstr(item.item_name),
		product=(specs and specs["variant_of"]) or item.item_code,
		qty=abs(flt(item.qty)),
		weight=specs["weight"] if specs else 0.0,
		rate=flt(item.rate),
	)


def get_cart_parcels(quotation) -> list[dict]:
	specs = get_cart_specs(quotation)
	return [
		{
			**get_parcel_dimensions(list(specs.values())),
			"weight": get_items_weight(get_cart_items(quotation, specs)) or DEFAULT_ITEM_WEIGHT_KG,
			"count": 1,
		}
	]


def get_shipping_phone(quotation) -> str | None:
	address = quotation.shipping_address_name or quotation.customer_address
	return (address and frappe.db.get_value("Address", address, "phone")) or quotation.contact_mobile


def find_option(quotation, delivery_option: str) -> dict:
	for option in get_delivery_options(quotation):
		if option["title"] == delivery_option:
			return option
	frappe.throw(_("Delivery option {0} is not available for this address.").format(delivery_option))
