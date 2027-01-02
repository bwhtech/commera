import frappe
from frappe import _

from commera.customers.addresses import get_addresses, get_country_list
from commera.localization import url
from commera.localization.address_countries import AddressCountries

no_cache = True


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.flags.redirect_location = f"{url('/account/login')}?redirect-to={url('/account/address')}"
		raise frappe.Redirect(302)
	context.billing_addresses = get_addresses()
	context.shipping_addresses = get_addresses(address_type="Shipping")
	countries = AddressCountries.current()
	context.country_list = countries.within(get_country_list())
	context.default_country = countries.market_default_country()
	context.breadcrumbs = [
		{
			"label": _("My Account"),
			"href": url("/account/"),
		},
		{
			"label": _("Address"),
			"href": "#",
		},
	]
