import frappe
from frappe import _

from commera.localization import url

no_cache = True


def get_context(context):
	user = frappe.session.user
	if user == "Guest":
		frappe.flags.redirect_location = f"{url('/account/login')}?redirect-to={url('/account/profile')}"
		raise frappe.Redirect(302)
	context.user_details = frappe.get_doc("User", user)
	context.breadcrumbs = [
		{
			"label": _("My Account"),
			"href": url("/account/"),
		},
		{
			"label": _("Profile"),
			"href": "#",
		},
	]
