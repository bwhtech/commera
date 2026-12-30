import frappe
from frappe import _
from frappe.website.utils import build_response

from commera.builder_themes.pages import is_builder_theme_path
from commera.localization import StorefrontLanguages, get_request_path, strip_language_prefix
from commera.localization.routing import get_api_method, is_page_path
from commera.platform.roles import has_app_permission

SETTINGS_DOCTYPE = "Commera Settings"

# First segments of the storefront pages after the language prefix; sitemap*, llms.txt and feeds list the catalogue.
STOREFRONT_SEGMENTS = frozenset(
	{
		"",
		"index",
		"index.md",
		"products",
		"products.md",
		"cart",
		"account",
		"b2b",
		"page",
		"gift-cards",
		"track-order",
		"storefront-cart",
		"storefront-login",
		"og-image",
		"llms.txt",
		"llms-full.txt",
		"feeds",
	}
)

# The guest APIs that serve the storefront. A private store answers them for staff only.
STOREFRONT_API_PREFIX = "commera.api.storefront."
# Staff sign in to preview the store, and a shopper who paid before it closed sees the payment land.
OPEN_STOREFRONT_API_METHODS = frozenset(
	{
		"commera.api.storefront.auth.send_login_code",
		"commera.api.storefront.auth.log_in",
		"commera.api.storefront.auth.log_out",
		"commera.api.storefront.browser_checkout.confirm_payment",
	}
)


def get_store_name() -> str:
	return (
		frappe.get_cached_doc(SETTINGS_DOCTYPE).store_name
		or frappe.get_cached_doc("Website Settings").app_name
		or ""
	)


def is_storefront_published() -> bool:
	from commera.storefront.cache import get_epoch_cached

	return bool(
		get_epoch_cached(
			"storefront_published",
			(),
			("shop", "prices"),
			lambda: int(bool(frappe.get_cached_doc(SETTINGS_DOCTYPE).storefront_published)),
			ttl=60,
		)
	)


def is_storefront_hidden() -> bool:
	"""The storefront is unpublished and this user may not see it yet."""
	return not is_storefront_published() and (frappe.session.user == "Guest" or not has_app_permission())


def is_storefront_api(method: str) -> bool:
	return method.startswith(STOREFRONT_API_PREFIX) and method not in OPEN_STOREFRONT_API_METHODS


def block_private_storefront_api():
	"""auth_hooks hook: a private store's pages show "coming soon", so its storefront APIs refuse too.
	Runs after the API key check, so staff who preview the store with a key pass."""
	method = get_api_method()
	if method and is_storefront_api(method) and is_storefront_hidden():
		frappe.throw(_("We're getting the store ready. Check back soon."), frappe.PermissionError)


def is_storefront_path(path: str) -> bool:
	"""A language-prefixed page path, a storefront page or a page of the active theme.
	The theme test takes the path as is: the renderer keeps the prefix of /ar/private/x too."""
	path = "/" + path.strip("/")
	language, rest = strip_language_prefix(path, include_unpublished=True)
	if language and is_page_path(rest):
		return True
	segment = path.strip("/").split("/", 1)[0]
	return segment in STOREFRONT_SEGMENTS or segment.startswith("sitemap") or has_theme_page(path)


def has_theme_page(path: str) -> bool:
	"""A page of the active theme at `path` in the default language, which has no prefix."""
	from commera.shop_themes.theme_resolver import find_theme_page

	return find_theme_page(path.strip("/"), StorefrontLanguages.load().default.code) is not None


class PrivateStorefrontPage:
	def __init__(self, path, http_status_code=None):
		self.path = path

	def can_render(self):
		path = get_request_path() or self.path
		return (is_storefront_path(path) or is_builder_theme_path(path)) and is_storefront_hidden()

	def render(self):
		website_settings = frappe.get_cached_doc("Website Settings")
		html = frappe.get_template("templates/storefront_private.html").render(
			{
				"store_name": get_store_name(),
				"logo": website_settings.banner_image,
				"favicon": website_settings.favicon,
			},
		)
		return build_response(
			self.path,
			html,
			503,
			{"Cache-Control": "no-store", "X-Robots-Tag": "noindex", "Retry-After": "86400"},
		)
