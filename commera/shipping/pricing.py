import frappe
from erpnext.setup.utils import get_exchange_rate
from frappe import _
from frappe.utils.caching import redis_cache
from frappe.utils.data import cint, cstr, flt

from commera.shipping.coverage import ships_to
from commera.shipping.providers import is_offline_provider
from commera.shipping.rates import get_live_quotes, get_open_rate_profiles, get_rate_details, get_rate_request

SERVICE_FIELDS = [
	"name",
	"title",
	"description",
	"provider",
	"service_code",
	"carrier",
	"markup_percent",
	"handling_fee",
	"backup_charge",
	"courier_choice",
	"delivery_time",
]

CHEAPEST = "Cheapest"
FASTEST = "Fastest"

UNPRICEABLE = object()

INFINITE_DAYS = 10**6

SERVICES_CACHE_TTL_SECONDS = 60 * 60


@redis_cache(ttl=SERVICES_CACHE_TTL_SECONDS)
def get_enabled_services() -> list[dict]:
	return frappe.get_all(
		"Shipping Service",
		filters={"enabled": 1},
		fields=SERVICE_FIELDS,
		order_by="creation asc",
	)


def find_service(title: str) -> dict | None:
	return frappe.db.get_value("Shipping Service", title, SERVICE_FIELDS, as_dict=True)


def quote_services(
	origin: dict | None,
	destination: dict,
	parcels: list[dict],
	cart: dict,
	cod: bool = False,
	shipping_rule: str | None = None,
) -> list[dict]:
	services = get_enabled_services()
	open_profiles = get_open_rate_profiles()
	if not (services or open_profiles):
		return []

	request = get_rate_request(origin, destination, parcels, cart, cod)
	providers = [
		service["provider"] for service in services if not is_offline_provider(service.get("provider"))
	] + open_profiles
	rates_by_provider = get_live_quotes(providers, request)
	quotes = [(service, pick_quote(service, rates_by_provider)) for service in services]

	rule = get_shipping_rule(shipping_rule, destination.get("country"))
	bands_by_service = get_rule_bands(rule)
	band_value = get_band_value(rule, cart)
	rows = [
		price_row(
			service,
			quote,
			cart,
			get_covering_band(bands_by_service.get(service["name"]), band_value),
		)
		for service, quote in quotes
	]
	rows += get_open_rate_rows(rates_by_provider, open_profiles, quotes, cart)
	return [row for row in rows if row is not None]


def has_delivery_options() -> bool:
	return bool(get_enabled_services() or get_open_rate_profiles())


def quote_key(service: dict, quote: dict | None = None) -> tuple:
	return (service.get("provider"), cstr((quote or service).get("service_code")))


def picks_courier_from_quotes(service) -> bool:
	return service.get("courier_choice") in (CHEAPEST, FASTEST)


def pick_quote(service: dict, rates_by_provider: dict) -> dict | None:
	rates = rates_by_provider.get(service.get("provider")) or []
	if not picks_courier_from_quotes(service):
		return next((rate for rate in rates if quote_key(service, rate) == quote_key(service)), None)
	if not rates:
		return None
	if service.get("courier_choice") == FASTEST:
		return min(
			rates, key=lambda rate: (cint(rate.get("transit_days")) or INFINITE_DAYS, flt(rate.get("amount")))
		)
	return min(rates, key=lambda rate: flt(rate.get("amount")))


def get_open_rate_rows(
	rates_by_provider: dict, open_profiles: list[str], quotes: list[tuple], cart: dict
) -> list[dict | None]:
	covered = {quote_key(service, quote) for service, quote in quotes}
	return [
		get_open_rate_row(provider, rate, cart)
		for provider in open_profiles
		for rate in rates_by_provider.get(provider, [])
		if (provider, cstr(rate.get("service_code"))) not in covered
	]


def get_open_rate_row(provider: str, rate: dict, cart: dict) -> dict | None:
	amount = get_live_amount({}, rate, cart)
	if amount is None:
		return None
	return {
		"title": f"{provider} {rate.get('service_name') or rate.get('service_code')}",
		"description": cstr(rate.get("description")),
		"provider": provider,
		"service_code": cstr(rate.get("service_code")),
		"amount": amount,
		"is_free": not amount,
		"is_live_rate": True,
		**get_rate_details(rate),
	}


def price_row(service: dict, quote: dict | None, cart: dict, band=None) -> dict | None:
	priced = price_service(service, quote, cart, band)
	if priced is UNPRICEABLE:
		return None
	amount, is_live_rate = priced
	return {
		"title": service["title"],
		"description": cstr(
			service.get("delivery_time") or service.get("description") or (quote or {}).get("description")
		),
		"provider": None if is_offline_provider(service.get("provider")) else service.get("provider"),
		"service_code": quote_key(service, quote)[1],
		"amount": amount,
		"is_free": not amount,
		"is_live_rate": is_live_rate,
		**get_rate_details(quote or {}),
	}


def price_service(service: dict, quote: dict | None, cart: dict, band=None):
	if band is not None:
		if band.free_shipping:
			return 0.0, False
		return flt(flt(band.shipping_amount) / get_conversion_rate(cart), 2), False

	live_amount = get_live_amount(service, quote, cart)
	if live_amount is not None:
		return live_amount, True

	# Set in company currency, as the Shipping Rule's bands are.
	backup_charge = flt(service.get("backup_charge"))
	if backup_charge > 0:
		return flt(backup_charge / get_conversion_rate(cart), 2), False
	return UNPRICEABLE


def get_shipping_rule(shipping_rule: str | None, country: str | None = None):
	"""The enabled rule, unless it lists countries and `country` is not one of them."""
	if not shipping_rule:
		return None
	try:
		rule = frappe.get_cached_doc("Shipping Rule", shipping_rule)
	except frappe.DoesNotExistError:
		return None
	if rule.disabled or (country and not ships_to(rule.name, country)):
		return None
	return rule


def get_rule_bands(rule) -> dict[str, list]:
	bands = {}
	for condition in rule.conditions if rule else []:
		if condition.shipping_service:
			bands.setdefault(condition.shipping_service, []).append(condition)
	return bands


def get_band_value(rule, cart: dict) -> float:
	if rule and rule.calculate_based_on == "Net Weight":
		return flt(cart.get("weight"))
	return flt(cart.get("base_net_total"))


def get_covering_band(bands: list | None, value: float):
	# On a shared boundary, the band that starts there wins: 80 in "0 to 80" and "80 and up" is free.
	covering = [
		band
		for band in bands or []
		if flt(band.from_value) <= value and (not flt(band.to_value) or value <= flt(band.to_value))
	]
	return max(covering, key=lambda band: flt(band.from_value), default=None)


def get_conversion_rate(cart: dict) -> float:
	return flt(cart.get("conversion_rate")) or 1.0


def get_live_amount(service: dict, quote: dict | None, cart: dict) -> float | None:
	if not quote:
		return None

	amount = convert_to_cart_currency(flt(quote.get("amount")), quote.get("currency"), cart)
	if amount is None:
		return None

	handling_fee = flt(service.get("handling_fee")) / get_conversion_rate(cart)
	return flt(amount * (1 + flt(service.get("markup_percent")) / 100) + handling_fee, 2)


def convert_to_cart_currency(amount: float, currency: str | None, cart: dict) -> float | None:
	cart_currency = cart.get("currency")
	if not currency or not cart_currency or currency == cart_currency:
		return amount

	try:
		conversion = flt(get_exchange_rate(currency, cart_currency))
	except Exception:
		conversion = 0.0
	if not conversion:
		frappe.log_error(
			title="Shipping rate conversion failed",
			message=f"No exchange rate {currency} -> {cart_currency}",
		)
		return None
	return amount * conversion


class UnpriceableDeliveryOptionError(frappe.ValidationError):
	"""Raised when a delivery option has neither a live quote nor a matching backup/band charge."""


def get_charge_amount(
	title: str,
	cart: dict,
	quoted_amount: float | None = None,
	shipping_rule: str | None = None,
	country: str | None = None,
) -> float:
	if quoted_amount is not None:
		return flt(quoted_amount, 2)

	service = find_service(title)
	if service is None:
		frappe.throw(
			_("Delivery option {0} no longer exists, and no quoted amount was stored for it.").format(title),
			exc=UnpriceableDeliveryOptionError,
		)

	rule = get_shipping_rule(shipping_rule, country)
	band = get_covering_band(get_rule_bands(rule).get(service["name"]), get_band_value(rule, cart))
	priced = price_service(service, None, cart, band)
	if priced is UNPRICEABLE:
		frappe.throw(
			_(
				"Delivery option {0} cannot be priced for this order. Set a Backup Charge on it, or a"
				" band on the store's Shipping Rule that covers this cart."
			).format(title),
			exc=UnpriceableDeliveryOptionError,
		)
	amount, _is_live_rate = priced
	return flt(amount, 2)


def get_charge_account(shipping_rule: str | None) -> str | None:
	if not shipping_rule:
		return None
	return frappe.get_cached_value("Shipping Rule", shipping_rule, "account")
