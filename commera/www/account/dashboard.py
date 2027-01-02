import frappe
from frappe import _

from commera.customers.addresses import get_addresses
from commera.localization import url

no_cache = True


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.flags.redirect_location = f"{url('/account/login')}?redirect-to={url('/account/')}"
		raise frappe.Redirect(302)
	context.user_details = frappe.get_cached_doc("User", frappe.session.user)

	billing_addresses = get_addresses()
	billing_addresses = billing_addresses[0] if billing_addresses else []

	context.billing_address = billing_addresses
	context.breadcrumbs = [
		{
			"label": _("My Account"),
			"href": "#",
		}
	]
