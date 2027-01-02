import re

import frappe
from frappe.model.document import Document

from commera.commera.doctype.commera_menu.commera_menu import SLOT_FIELDS, validate_menu_slot
from commera.shop_themes.doctype.shop_theme.shop_theme import clear_render_theme_context
from commera.shop_themes.route_patterns import (
	TEMPLATE_PATH_PATTERN,
	template_requires_auth,
	validate_route_pattern,
	validate_template_path,
)

DEFAULT_THEME = "Commera Standard"
# Bundled theme routes, matched on the path without its language prefix. Also seeded on install and
# migrate: a fresh install marks patches applied without running them.
DEFAULT_ROUTES = [
	{"url_pattern": r"^$", "template_path": "pages/index.html", "requires_auth": 0},
	{
		"url_pattern": r"^products$",
		"template_path": "pages/products/list.html",
		"requires_auth": 0,
	},
	{
		"url_pattern": r"^products/(?P<route>.+)$",
		"template_path": "pages/products/details.html",
		"requires_auth": 0,
	},
	{"url_pattern": r"^cart$", "template_path": "pages/cart/cart.html", "requires_auth": 0},
	# requires_auth 0 on purpose: the resolver's gate 403s before the controller can send a guest to the cart.
	{
		"url_pattern": r"^cart/checkout$",
		"template_path": "pages/cart/checkout.html",
		"requires_auth": 0,
	},
	{
		"url_pattern": r"^cart/recover$",
		"template_path": "pages/cart/recover.html",
		"requires_auth": 0,
	},
	{
		"url_pattern": r"^cart/(?!checkout$|recover$)(?P<codes>.+)$",
		"template_path": "pages/cart/permalink.html",
		"requires_auth": 0,
	},
	{
		"url_pattern": r"^account/dashboard$",
		"template_path": "pages/account/dashboard.html",
		"requires_auth": 1,
	},
	{
		"url_pattern": r"^account/profile$",
		"template_path": "pages/account/profile.html",
		"requires_auth": 1,
	},
	{
		"url_pattern": r"^account/orders$",
		"template_path": "pages/account/orders/index.html",
		"requires_auth": 1,
	},
	# requires_auth 0 on purpose: a guest opens the private order link; the controller checks its key.
	{
		"url_pattern": r"^account/orders/detail$",
		"template_path": "pages/account/orders/detail.html",
		"requires_auth": 0,
	},
	{
		"url_pattern": r"^track-order$",
		"template_path": "pages/track_order.html",
		"requires_auth": 0,
	},
	# Specific balance route must precede the tokenized <token> regex so "balance" is not matched as a token.
	{
		"url_pattern": r"^gift-cards/balance$",
		"template_path": "pages/gift_card_balance.html",
		"requires_auth": 0,
	},
	{
		"url_pattern": r"^gift-cards/(?P<token>[A-Za-z0-9_-]+)$",
		"template_path": "pages/gift_card.html",
		"requires_auth": 0,
	},
	{
		"url_pattern": r"^account/gift-cards$",
		"template_path": "pages/account/gift_cards.html",
		"requires_auth": 1,
	},
	{
		"url_pattern": r"^abandoned-checkout-unsubscribe$",
		"template_path": "pages/abandoned_checkout_unsubscribe.html",
		"requires_auth": 0,
	},
	# requires_auth 0 on purpose: this is the gateway return URL, so the page asks for the login itself.
	{
		"url_pattern": r"^account/orders/confirmation$",
		"template_path": "pages/account/orders/confirmation.html",
		"requires_auth": 0,
	},
	{
		"url_pattern": r"^account/wishlist$",
		"template_path": "pages/account/wishlist.html",
		"requires_auth": 1,
	},
	{
		"url_pattern": r"^account/address$",
		"template_path": "pages/account/address.html",
		"requires_auth": 1,
	},
	{
		"url_pattern": r"^b2b/apply$",
		"template_path": "pages/b2b/apply.html",
		"requires_auth": 1,
	},
	{
		"url_pattern": r"^account/quotes$",
		"template_path": "pages/account/quotes/index.html",
		"requires_auth": 1,
	},
	{
		"url_pattern": r"^account/quotes/detail$",
		"template_path": "pages/account/quotes/detail.html",
		"requires_auth": 1,
	},
	{
		"url_pattern": r"^account/login$",
		"template_path": "pages/account/login.html",
		"requires_auth": 0,
	},
	{
		"url_pattern": r"^account/signup$",
		"template_path": "pages/account/signup.html",
		"requires_auth": 0,
	},
	# requires_auth 0 on purpose: a published content page is public, and the controller is what lets
	# an editor preview an unpublished one.
	{
		"url_pattern": r"^page/(?P<route>.+)$",
		"template_path": "pages/shop_web_page.html",
		"requires_auth": 0,
	},
]

COMPILED_ROUTES_CACHE_KEY = "shop_theme_compiled_routes"


class ShopThemeSettings(Document):
	def validate(self):
		self.validate_routes()
		self.validate_menu_slots()

	def validate_routes(self):
		for row in self.get("routes") or []:
			validate_route_pattern(row.url_pattern)
			validate_template_path(row.template_path, row.requires_auth)

	def validate_menu_slots(self):
		# Only a changed slot, so an old wrong pick does not block saving the routes.
		for menu_type, fieldname in SLOT_FIELDS.items():
			menu = self.get(fieldname)
			if menu and self.has_value_changed(fieldname):
				validate_menu_slot(menu, menu_type)

	def on_update(self):
		clear_settings_cache()


def seed_default_routes():
	"""Add any missing default route; idempotent on url_pattern so custom routes survive."""
	settings = frappe.get_single("Shop Theme Settings")
	existing_patterns = {row.url_pattern for row in settings.routes}

	missing_routes = [route for route in DEFAULT_ROUTES if route["url_pattern"] not in existing_patterns]
	if not missing_routes:
		return

	for route in missing_routes:
		settings.append("routes", route)

	settings.save(ignore_permissions=True)


def clear_settings_cache():
	frappe.cache.delete_keys(COMPILED_ROUTES_CACHE_KEY)
	frappe.local.shop_theme_compiled_routes = None
	# The active theme lives on this Single, so the memoised render context is stale too.
	clear_render_theme_context()


def build_compiled_routes():
	settings = frappe.get_cached_doc("Shop Theme Settings")
	compiled = []
	for row in settings.get("routes") or []:
		if not TEMPLATE_PATH_PATTERN.fullmatch((row.template_path or "").strip()):
			continue
		try:
			pattern = validate_route_pattern(row.url_pattern)
		except (re.error, frappe.ValidationError):
			continue
		compiled.append(
			{
				"pattern": pattern,
				"template_path": row.template_path,
				"requires_auth": bool(row.requires_auth) or template_requires_auth(row.template_path),
			}
		)
	return {"routes": compiled, "dynamic_pages_enabled": bool(settings.dynamic_pages_enabled)}


def get_compiled_routes():
	# Memoised on frappe.local over redis too: regex compilation showed up hot per request.
	routes = getattr(frappe.local, "shop_theme_compiled_routes", None)
	if routes is None:
		routes = frappe.cache.get_value(COMPILED_ROUTES_CACHE_KEY, generator=build_compiled_routes)
		frappe.local.shop_theme_compiled_routes = routes
	return routes


def set_default_theme():
	settings = frappe.get_doc("Shop Theme Settings")
	settings.active_theme = DEFAULT_THEME
	settings.dynamic_pages_enabled = 1
	settings.save(ignore_permissions=True)
