import frappe

from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import (
	clear_settings_cache,
	seed_default_routes,
)


def execute():
	# An earlier version of this form accepted public requests. Keep custom templates intact.
	frappe.db.set_value(
		"Shop Themed Route",
		{"url_pattern": "^b2b/apply$", "template_path": "pages/b2b/apply.html", "requires_auth": 0},
		"requires_auth",
		1,
		update_modified=False,
	)
	clear_settings_cache()
	seed_default_routes()
