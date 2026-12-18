import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.query_builder.functions import Coalesce
from frappe.rate_limiter import rate_limit
from frappe.utils.data import cstr

from commera.api.payments import (
	COD_PAYMENT_MODE,
	cart_write_lock,
	get_checkout_cart,
	get_checkout_payment_methods,
	get_quotation_for_cart,
	recheck_cart_checkout,
	validate_cart_is_not_in_checkout,
)
from commera.api.shipping import get_priced_checkout_summary
from commera.cart_prices import is_priced_in
from commera.commera_ecommerce.doctype.commera_cart.commera_cart import (
	get_code_states,
	get_quantities_by_item_code,
	get_session_cart,
)
from commera.commera_payment_gateways.connectors import get_available_payment_modes
from commera.core import _get_cart_quotation
from commera.discounts.selection import get_discount_codes
from commera.guest import is_guest
from commera.localization import url
from commera.localization.address_countries import AddressCountries
from commera.localization.cart_currency import get_cart_delivery_configuration
from commera.localization.market_prices import MarketPrices
from commera.localization.resolver import get_localization
from commera.sdk.catalog import set_product_titles
from commera.utils import (
	format_addresses,
	get_addresses,
	get_cod_configuration,
	get_country_list,
	get_directions_url,
	get_free_delivery,
	get_pickup_addresses,
	get_pickup_warehouses,
	get_store_company,
)

# from commera.api.utils import auth_required

no_cache = True

# The default theme's country picker has always started here.
LEGACY_DEFAULT_COUNTRY = {"name": "Saudi Arabia", "code": "sa"}
CHECKOUT_PREFILL_PARAMS = {
	"checkout[email]": "email",
	"checkout[shipping_address][first_name]": "first_name",
	"checkout[shipping_address][last_name]": "last_name",
	"checkout[shipping_address][address1]": "full_address",
	"checkout[shipping_address][address2]": "landmark",
	"checkout[shipping_address][city]": "city",
	"checkout[shipping_address][province]": "state",
	"checkout[shipping_address][country]": "country",
	"checkout[shipping_address][zip]": "po_box",
}


# @auth_required
def get_context(context, allow_guest: bool = False):
	commera_settings = frappe.get_cached_doc("Commera Settings")
	if is_guest():
		if not allow_guest:
			cart_url = url("/cart")
			if frappe.request and (query_string := frappe.safe_decode(frappe.request.query_string)):
				cart_url = f"{cart_url}?{query_string}"
			frappe.redirect(cart_url)
		set_guest_cart_context(context)
	else:
		set_cart_context(context, commera_settings)
	context.is_guest = is_guest()
	payment_methods = get_checkout_payment_methods(context.cart_quotation)
	context.payment_gateways = [method for method in payment_methods if method != COD_PAYMENT_MODE]
	context.show_cod = int(COD_PAYMENT_MODE in payment_methods)
	# The list refreshes in the browser after the address step, so label every enabled gateway.
	context.payment_gateway_labels = {gateway: _(gateway) for gateway in get_available_payment_modes()}
	countries = AddressCountries.current()
	context.phone_country_list = get_country_list()
	context.country_list = countries.within(context.phone_country_list)
	context.default_country = countries.market_default_country()
	context.default_country_row = get_default_country_row(context.country_list, context.default_country)
	context.checkout_prefill = get_checkout_prefill(context.country_list)
	context.billing_country_row = get_default_country_row(
		context.country_list, context.checkout_prefill.get("country") or context.default_country_row["name"]
	)
	context.store_pickup_addresses = (
		get_store_pickup_addresses() if commera_settings.store_pickup_enabled else []
	)
	context.delivery_charge, context.delivery_charge_applicable_below = get_cart_delivery_configuration(
		context.cart_quotation
	)
	context.cod_charge_applicable_below, context.cod_charge = get_cod_configuration()
	context.breadcrumbs = [
		{
			"label": _("Cart"),
			"href": url("/cart/"),
		},
		{
			"label": _("Checkout", context="Storefront checkout"),
			"href": "#",
		},
	]


def get_default_country_row(country_list: list[dict], default_country: str | None) -> dict:
	"""Keep the legacy default only while this market allows it."""
	for name in (default_country, LEGACY_DEFAULT_COUNTRY["name"]):
		if row := next((row for row in country_list if row["name"] == name), None):
			return row
	shopper_country = get_localization().country
	if row := next((row for row in country_list if row["code"] == shopper_country), None):
		return row
	store_company = get_store_company()
	store_country = store_company and frappe.get_cached_value("Company", store_company, "country")
	if row := next((row for row in country_list if row["name"] == store_country), None):
		return row
	return country_list[0] if country_list else {"name": "", "code": ""}


def get_checkout_prefill(country_list: list[dict]) -> dict:
	prefill = {}
	for param, field in CHECKOUT_PREFILL_PARAMS.items():
		if value := cstr(frappe.form_dict.get(param)).strip():
			prefill[field] = value

	if country := prefill.pop("country", "").lower():
		country_name = next(
			(row["name"] for row in country_list if country in (row["name"].lower(), row["code"].lower())),
			None,
		)
		if country_name:
			prefill["country"] = country_name
	return prefill


def set_guest_cart_context(context):
	# The guest's cart lives in the browser until the address step books it to the typed email.
	context.cart_quotation = None
	context.cart_needs_refresh = False
	context.cart_payable_total = 0
	context.checkout_summary = {}
	context.free_delivery_above, context.free_delivery_shortfall = None, 0
	context.coupon_code = ""
	context.discount_code_states = []
	context.items = []
	context.billing_addresses = []
	context.shipping_addresses = []


def set_cart_context(context, commera_settings):
	cart_quotation = _get_cart_quotation()
	if not cart_quotation or not cart_quotation.items:
		frappe.redirect(url("/cart"))
	default_price_list = MarketPrices.current().compare_at_price_list
	context.cart_quotation = cart_quotation
	context.cart_needs_refresh = cart_needs_refresh(cart_quotation)
	context.checkout_summary = get_priced_checkout_summary(cart_quotation)
	context.cart_payable_total = context.checkout_summary["total"]
	context.update(get_free_delivery(cart_quotation))
	context.coupon_code = get_coupon_code(cart_quotation)
	context.discount_code_states = get_code_states(cart_quotation)
	items = get_checkout_items(cart_quotation)
	if (
		default_price_list
		and not context.cart_needs_refresh
		and is_priced_in(cart_quotation, MarketPrices.current())
	):
		_sale, compare_at = MarketPrices.current().get_base_rates([item.item_code for item in items])
		for item in items:
			item["default_price"] = compare_at.get(item.item_code)
	context.items = items
	context.billing_addresses = get_addresses()
	context.shipping_addresses = get_addresses(address_type="Shipping")


def cart_needs_refresh(quotation, *, for_update: bool = True) -> bool:
	server_cart = get_session_cart(for_update=for_update)
	if quotation.is_new() or not server_cart:
		return False
	if not is_priced_in(quotation, MarketPrices.current()):
		return True
	quotation_lines = [row for row in quotation.items if not row.is_free_item]
	return get_quantities_by_item_code(server_cart.get_selected_lines()) != get_quantities_by_item_code(
		quotation_lines
	)


# The page calls this on load when cart_needs_refresh, so the page GET never writes the cart.
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=100, seconds=60 * 60)
def refresh_checkout_cart() -> dict:
	result = rebuild_changed_checkout(_get_cart_quotation())
	return {"refreshed": result == "refreshed", "redirect": url("/cart") if result == "empty" else None}


def rebuild_changed_checkout(quotation) -> str:
	if not cart_needs_refresh(quotation, for_update=False):
		return "unchanged"
	try:
		released = validate_cart_is_not_in_checkout(quotation.name)
	except frappe.ValidationError:
		frappe.clear_last_message()
		return "unchanged"
	with cart_write_lock(quotation):
		try:
			recheck_cart_checkout(quotation, released)
		except frappe.ValidationError:
			frappe.clear_last_message()
			return "unchanged"
		if not cart_needs_refresh(quotation):
			return "unchanged"
		if not get_session_cart().get_selected_lines():
			return "empty"
		get_quotation_for_cart(get_checkout_cart({}), quotation)
	return "refreshed"


def get_coupon_code(cart_quotation):
	return next(iter(get_discount_codes(cart_quotation)), "")


def get_checkout_items(cart_quotation):
	quotation_item = DocType("Quotation Item")
	style_attribute_variant = DocType("Style Attribute Variant")
	color_size_item = DocType("Color Size Item")
	website_slideshow_item = DocType("Website Slideshow Item")
	item = DocType("Item")
	item_variant_attribute = DocType("Item Variant Attribute")
	query = (
		frappe.qb.from_(color_size_item)
		.left_join(quotation_item)
		.on(quotation_item.item_code == color_size_item.item_code)
		.left_join(style_attribute_variant)
		.on(color_size_item.parent == style_attribute_variant.name)
		.left_join(website_slideshow_item)
		.on(website_slideshow_item.parent == style_attribute_variant.name)
		.left_join(item)
		.on(item.name == style_attribute_variant.item_style)
		.left_join(item_variant_attribute)
		.on(
			(item_variant_attribute.parent == quotation_item.item_code)
			& (item_variant_attribute.attribute == "Size")
		)
		.where(quotation_item.parent == cart_quotation.name)
		.select(
			style_attribute_variant.name,
			style_attribute_variant.item_style,
			style_attribute_variant.display_name,
			item.brand,
			item.item_name,
			website_slideshow_item.image.as_("image"),
			quotation_item.item_code,
			quotation_item.qty,
			quotation_item.rate,
			quotation_item.price_list_rate,
			quotation_item.amount,
			quotation_item.custom_code_discount,
			Coalesce(item_variant_attribute.attribute_value, color_size_item.size).as_("size"),
		)
		.groupby(quotation_item.name)
	)
	return set_product_titles(query.run(as_dict=True))


def get_store_pickup_addresses():
	# Not cached: an owner who adds a pickup address in the dashboard expects checkout to offer it now.
	options = []
	for warehouse, address in get_pickup_addresses(get_pickup_warehouses()).items():
		option = format_addresses([address], address_type="Shop")[0]
		option["warehouse_name"] = warehouse
		option["directions_url"] = get_directions_url(address.custom_store_location)
		options.append(option)
	return options
