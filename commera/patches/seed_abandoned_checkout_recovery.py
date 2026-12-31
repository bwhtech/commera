import frappe

from commera.automation.reference_flows import ensure_abandoned_checkout_flow
from commera.emails.notifications import seed_customer_emails
from commera.platform.roles import add_commera_roles
from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import (
	clear_settings_cache,
	seed_default_routes,
)

OLD_PERMALINK_PATTERN = r"^cart/(?!checkout$)(?P<codes>.+)$"
NEW_PERMALINK_PATTERN = r"^cart/(?!checkout$|recover$)(?P<codes>.+)$"


def execute():
	add_commera_roles()
	seed_customer_emails()
	ensure_abandoned_checkout_flow()
	update_cart_permalink_route()
	seed_default_routes()


def update_cart_permalink_route():
	if not frappe.db.exists("DocType", "Shop Theme Settings"):
		return
	settings = frappe.get_single("Shop Theme Settings")
	changed = False
	for row in settings.get("routes") or []:
		if row.url_pattern == OLD_PERMALINK_PATTERN:
			row.url_pattern = NEW_PERMALINK_PATTERN
			changed = True
	if changed:
		settings.save(ignore_permissions=True)
		clear_settings_cache()
