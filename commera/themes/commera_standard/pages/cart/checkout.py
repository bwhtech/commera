import frappe
from frappe import _

from commera import seo
from commera.b2b.accounts import get_customer_credit_summary
from commera.b2b.settings import get_b2b_context, get_estimated_due_date
from commera.localization.address_countries import AddressCountries, get_market_switches
from commera.localization.address_states import get_address_format, get_phone_countries
from commera.sdk import account, checkout, shop
from commera.sdk.format import url

no_cache = True


def get_context(context):
	is_guest = frappe.session.user == "Guest"
	context.countries = shop.list_countries()
	context.other_markets = shop.list_other_market_countries()
	context.saved_addresses = [] if is_guest else account.list_addresses()
	context.pickup_locations = checkout.list_pickup_locations()
	country_titles = {country["name"]: country["title"] for country in context.countries}
	for address in context.saved_addresses:
		country = address["country"]
		country_titles[country] = _(country)
	b2b = get_b2b_context()
	if b2b.get("can_use_invoice") and b2b.get("customer"):
		b2b["credit"] = get_customer_credit_summary(b2b["customer"])
		b2b["estimated_due_date"] = get_estimated_due_date(b2b.get("payment_terms"))
		b2b["due_label"] = _("Due {0}")
		b2b["available_credit_label"] = _("Available credit")
	user_email = None
	if not is_guest:
		user_email = frappe.db.get_value("User", frappe.session.user, "email") or frappe.session.user
	context.checkout_config = {
		"is_guest": is_guest,
		"email": user_email,
		"country": AddressCountries.current().default_country(),
		"country_titles": country_titles,
		"default_address_format": get_address_format(None),
		"phone_countries": get_phone_countries(),
		"saved_addresses": [address["name"] for address in context.saved_addresses],
		"saved_countries": {address["name"]: address["country"] for address in context.saved_addresses},
		"market_switches": get_market_switches(context.other_markets),
		"pickup_titles": {location["id"]: location["title"] for location in context.pickup_locations},
		"sign_in_url": f"{url('/account/login')}?redirect-to={url('/cart/checkout')}",
		"b2b": b2b,
	}
	context.seo = seo.build_page_seo(
		{"noindex": 1}, display_name=_("Checkout", context="Storefront checkout")
	)
	return context
