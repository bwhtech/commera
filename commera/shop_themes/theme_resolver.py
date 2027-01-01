import importlib.util
import os
import re
from urllib.parse import quote

import frappe
from frappe.utils.jinja import get_jenv
from frappe.website.doctype.website_settings.website_settings import get_website_settings
from frappe.website.utils import build_response
from jinja2 import BaseLoader, BytecodeCache, TemplateNotFound
from jinja2.utils import LRUCache

import commera.sdk
from commera.localization import get_localization, get_request_path, get_route_path, url
from commera.localization.routing import localize_path
from commera.shop_themes.doctype.shop_theme.shop_theme import (
	get_previewed_theme,
	get_render_theme_context,
	is_within_directory,
	resolve_active_theme,
)
from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import get_compiled_routes
from commera.shop_themes.jinja_helpers import get_shop_theme_settings
from commera.shop_themes.route_patterns import has_language_group
from commera.shop_themes.storefront_header import render_storefront_header
from commera.shop_themes.theme_records import find_record, get_record, is_record_path
from commera.storefront.frame import get_shop_details

# page_renderer runs before every built-in renderer: a segment missing here is a route hijack, not a 404.
RESERVED_PATH_SEGMENTS = frozenset(
	{
		"api",
		"app",
		"assets",
		"backups",
		"desk",
		"files",
		"login",
		"method",
		"og-image",
		"private",
		"robots.txt",
		"sitemap.xml",
		"llms.txt",
		"llms-full.txt",
		"feeds",
		"socket.io",
		"update-password",
		"website_script.js",
	}
)

# Bare template names resolve from a theme only under this prefix: otherwise a theme could shadow
# templates/includes/header.html and silently disconnect the menu manager and footer editor.
THEME_OVERRIDABLE_PREFIX = "components/"

DEFAULT_APP_NAME = "Commera"

NOT_FOUND_TEMPLATE = "pages/404.html"
PREVIEW_BAR_TEMPLATE = "commera/templates/includes/theme-preview-bar.html"
LOGIN_TEMPLATE = "pages/account/login.html"
TEMPLATE_SUFFIX_PATTERN = re.compile(r"^[a-z0-9_-]+$")


_theme_file_cache: dict[tuple[tuple[str, ...], str], str | None] = {}
_template_source_cache: dict[str, tuple[float, str]] = {}


def _is_dev_reload() -> bool:
	return bool(frappe.conf.get("developer_mode") or frappe._dev_server or frappe.flags.in_test)


def find_theme_file(theme_dirs, relative_path):
	dev_reload = _is_dev_reload() or any(is_record_path(theme_dir) for theme_dir in theme_dirs)
	cache_key = (tuple(theme_dirs), relative_path)
	if not dev_reload and cache_key in _theme_file_cache:
		return _theme_file_cache[cache_key]
	found = None
	for theme_dir in theme_dirs:
		if is_record_path(theme_dir):
			found = find_record(theme_dir, relative_path)
			if found:
				break
			continue
		candidate = os.path.join(theme_dir, relative_path)
		if is_within_directory(theme_dir, candidate) and os.path.isfile(candidate):
			found = candidate
			break
	if not dev_reload:
		if len(_theme_file_cache) > 2048:
			_theme_file_cache.clear()
		_theme_file_cache[cache_key] = found
	return found


page_controller_modules = {}


def load_page_controller(theme_dirs, template_relative_path):
	controller_relative_path = f"{os.path.splitext(template_relative_path)[0]}.py"
	controller_path = find_theme_file(theme_dirs, controller_relative_path)
	if not controller_path:
		return None

	cached = page_controller_modules.get(controller_path)
	if not _is_dev_reload() and cached is not None:
		return cached[1]
	modified_time = os.path.getmtime(controller_path)
	if cached and cached[0] == modified_time:
		return cached[1]

	module_name = build_controller_module_name(theme_dirs, controller_path, controller_relative_path)
	spec = importlib.util.spec_from_file_location(module_name, controller_path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	page_controller_modules[controller_path] = (modified_time, module)
	return module


def build_controller_module_name(theme_dirs, controller_path, relative_path):
	theme_slug = ""
	for theme_dir in theme_dirs:
		if os.path.join(theme_dir, relative_path) == controller_path:
			theme_slug = os.path.basename(theme_dir.rstrip(os.sep))
			break

	page_slug = os.path.splitext(relative_path)[0]
	for separator in (os.sep, "/", "-", "."):
		page_slug = page_slug.replace(separator, "_")

	return f"commera.shop_themes.theme_pages.{theme_slug}.{page_slug}"


def _controller_ssr_policy(module) -> tuple[bool, frozenset[str]]:
	cacheable = bool(getattr(module, "cacheable_ssr", False)) and not bool(getattr(module, "no_cache", False))
	if not cacheable:
		return False, frozenset()
	raw_params = getattr(module, "ssr_query_params", None)
	return True, frozenset(raw_params) if raw_params is not None else frozenset()


def get_page_ssr_query_params(route_path: str, language_code: str | None = None) -> frozenset[str] | None:
	"""Return controller-declared SSR query params for `route_path`, or None if uncacheable."""
	page = find_theme_page((route_path or "").strip("/"), language_code)
	if not page:
		return None
	theme_dirs, template_path, requires_auth, _match = page
	if requires_auth:
		return None
	module = load_page_controller(theme_dirs, template_path)
	if not module:
		return None
	cacheable, allowed_params = _controller_ssr_policy(module)
	return allowed_params if cacheable else None


def run_page_controller(theme_dirs, template_relative_path, context) -> tuple[bool, frozenset[str]]:
	"""Run the page controller and return `(cacheable_ssr, ssr_query_params)` (opt-in)."""
	module = load_page_controller(theme_dirs, template_relative_path)
	if not module:
		return False, frozenset()
	cacheable, allowed_params = _controller_ssr_policy(module)
	if hasattr(module, "get_context"):
		data = module.get_context(context)
		if data:
			context.update(data)
	return cacheable, allowed_params


LAYOUT_PAGES_BY_TEMPLATE = {
	"pages/index.html": ("index",),
	"pages/products/details.html": ("product",),
	"pages/products/list.html": ("products", "search"),
	"pages/shop_web_page.html": ("page",),
}


def _preload_page_layouts(template_path: str | None) -> None:
	theme_context = get_render_theme_context()
	theme_names = theme_context.get("names")
	if not theme_names or theme_context.get("theme_type") == "Classic":
		return
	from commera.shop_themes.layout_cache import preload_published_layouts

	pages = ["header_group", "footer_group", *LAYOUT_PAGES_BY_TEMPLATE.get(template_path or "", ())]
	preload_published_layouts(theme_names, pages)


class ThemePageRenderer:
	def __init__(self, path, http_status_code=None):
		self.path = path
		self.http_status_code = http_status_code
		self.theme_dirs = None
		self.template_path = None
		self.match = None
		self.requires_auth = False

	def can_render(self):
		path = self.get_request_path()
		page = find_theme_page(path, get_localization().language.code)
		if not page and path.startswith("account/"):
			page = find_account_not_found_page(path)
			if page:
				self.http_status_code = 404
		if not page:
			return False

		self.theme_dirs, self.template_path, self.requires_auth, self.match = page
		return True

	def get_request_path(self):
		# The path without its language prefix, not what website_route_rules rewrote it to.
		# Only a localized request loses its prefix: /ar/private/x stays outside the storefront.
		if getattr(frappe.local, "request", None):
			return get_route_path().strip("/")
		localized = localize_path(self.path)
		return (localized.route_path if localized else self.path).strip("/")

	def render(self):
		if self.requires_auth and frappe.session.user == "Guest":
			self.redirect_guest_to_login()

		_preload_page_layouts(self.template_path)
		context = build_base_context(self.match)
		try:
			controller_cacheable, ssr_query_params = run_page_controller(
				self.theme_dirs, self.template_path, context
			)
		except (frappe.PageDoesNotExistError, frappe.DoesNotExistError):
			if not find_theme_file(self.theme_dirs, NOT_FOUND_TEMPLATE):
				raise
			return self.render_not_found(extra_headers=context.get("response_headers"))
		template_path = resolve_template_suffix_path(
			self.theme_dirs,
			self.template_path,
			context.get("template_suffix") or (context.get("gift_card") or {}).get("template_suffix"),
		)
		html = self.render_with_theme_loader(context, template_path=template_path)
		status = self.http_status_code or context.get("http_status_code") or 200
		headers = dict(context.get("response_headers") or {}) or None
		if (
			status == 200
			and not self.requires_auth
			and controller_cacheable
			and not context.get("skip_ssr_cache")
		):
			from commera.storefront.cache import is_cacheable_ssr_request, store_cached_ssr_response

			route_path = self.get_request_path()
			if is_cacheable_ssr_request(route_path, allowed_query_params=ssr_query_params):
				store_cached_ssr_response(route_path, html, allowed_query_params=ssr_query_params)
				headers = {**(headers or {}), "X-Commera-Cache": "MISS"}
		return build_response(self.path, html, status, headers)

	def redirect_guest_to_login(self):
		"""Send a guest to the theme's own login page, which returns them here after signing in."""
		if not find_theme_file(self.theme_dirs, LOGIN_TEMPLATE):
			raise frappe.PermissionError
		return_path = quote(get_request_path() or "/" + self.path.strip("/"), safe="/")
		frappe.flags.redirect_location = f"{url('/account/login')}?redirect-to={return_path}"
		raise frappe.Redirect(302)

	def render_not_found(self, extra_headers=None):
		html = self.get_not_found_html()
		headers = {"Cache-Control": "no-store", **(extra_headers or {})}
		return build_response(self.path, html, 404, headers)

	def get_not_found_html(self):
		frappe.clear_last_message()
		self.template_path = NOT_FOUND_TEMPLATE
		context = build_base_context(None)
		run_page_controller(self.theme_dirs, self.template_path, context)
		return self.render_with_theme_loader(context)

	def render_with_theme_loader(self, context, template_path=None):
		theme_env = get_theme_environment(get_jenv(), self.theme_dirs)
		template = theme_env.get_template(f"theme://{template_path or self.template_path}")
		return add_preview_bar(template.render(context))


def add_preview_bar(html):
	theme_name = get_previewed_theme()
	if not theme_name or theme_name != get_render_theme_context()["theme_name"]:
		return html
	bar = frappe.render_template(  # nosemgrep: frappe-ssti
		PREVIEW_BAR_TEMPLATE, {"theme_name": theme_name, "live_theme": resolve_active_theme()}
	)
	page, body_end, rest = html.rpartition("</body>")
	return f"{page}{bar}{body_end}{rest}" if body_end else html


def resolve_template_suffix_path(theme_dirs, template_path: str, suffix: str | None) -> str:
	"""Resolve `<stem>.<suffix><ext>` inside `theme_dirs` when `suffix` matches `[a-z0-9_-]+`."""
	clean_suffix = (suffix or "").strip().lower()
	if not clean_suffix or not TEMPLATE_SUFFIX_PATTERN.fullmatch(clean_suffix):
		return template_path
	stem, ext = os.path.splitext(template_path)
	candidate = f"{stem}.{clean_suffix}{ext}"
	return candidate if find_theme_file(theme_dirs, candidate) else template_path


def find_theme_page(request_path, language_code=None):
	"""(theme dirs, template path, requires_auth, match) of the active theme's page, or None."""
	theme_context = get_render_theme_context()
	if not theme_context["theme_name"] or not theme_context["dirs"]:
		return None

	settings = get_compiled_routes()
	legacy_path = f"{language_code.lower()}/{request_path}".rstrip("/") if language_code else None
	matched_route, match = match_route(settings["routes"], request_path, legacy_path)
	if matched_route:
		template_path, requires_auth = matched_route["template_path"], matched_route["requires_auth"]
	elif is_dynamic_page(settings, request_path):
		template_path, requires_auth = f"pages/{request_path}.html", False
	else:
		return None

	# No fallback template: a theme that lacks this page declines and stock frappe routing serves it.
	if not find_theme_file(theme_context["dirs"], template_path):
		return None
	return theme_context["dirs"], template_path, requires_auth, match


def find_account_not_found_page(path):
	# Unknown account URLs must not fall through to another app's portal renderer.
	route, _match = match_route(get_compiled_routes()["routes"], path)
	if route:
		return None
	theme = get_render_theme_context()
	if find_theme_file(theme["dirs"], NOT_FOUND_TEMPLATE):
		return theme["dirs"], NOT_FOUND_TEMPLATE, False, None
	return None


def match_route(routes, request_path, legacy_path=None):
	"""`legacy_path` is the path as it was under /<lang>/. A route that the language patch kept
	with its (?P<lang>…) group matches it, so it still wins in its old place."""
	for route in routes:
		is_legacy = legacy_path is not None and has_language_group(route["pattern"].pattern)
		match = route["pattern"].match(legacy_path if is_legacy else request_path)
		if match:
			return route, match
	return None, None


def is_dynamic_page(settings, request_path):
	if not settings["dynamic_pages_enabled"] or not request_path:
		return False

	segments = request_path.split("/")

	# werkzeug percent-decodes request.path, so %2e%2e%2f arrives here as "..".
	if ".." in segments:
		return False

	return segments[0] not in RESERVED_PATH_SEGMENTS


class ThemeFallbackLoader(BaseLoader):
	def __init__(self, theme_dirs, fallback_loader):
		self.theme_dirs = tuple(theme_dirs)
		self.fallback_loader = fallback_loader

	def get_source(self, environment, template):
		if template.startswith("theme://"):
			relative_path = template[len("theme://") :]
			full_path = find_theme_file(self.theme_dirs, relative_path)
			if full_path:
				return read_template_source(full_path)
			raise TemplateNotFound(template)

		if template.startswith(THEME_OVERRIDABLE_PREFIX):
			full_path = find_theme_file(self.theme_dirs, template)
			if full_path:
				return read_template_source(full_path)

		return self.fallback_loader.get_source(environment, template)


def read_template_source(full_path):
	if is_record_path(full_path):
		return get_record(full_path).content, full_path, lambda: True
	dev_reload = _is_dev_reload()
	cached = _template_source_cache.get(full_path)
	if not dev_reload and cached is not None:
		return cached[1], full_path, lambda: True
	modified_time = os.path.getmtime(full_path)
	if cached is not None and cached[0] == modified_time:
		source = cached[1]
	else:
		# nosemgrep: security.frappe-security-file-traversal
		with open(full_path) as source_file:
			source = source_file.read()
		if len(_template_source_cache) > 512:
			_template_source_cache.clear()
		_template_source_cache[full_path] = (modified_time, source)
	if not dev_reload:
		return source, full_path, lambda: True
	return (
		source,
		full_path,
		lambda path=full_path, modified=modified_time: os.path.getmtime(path) == modified,
	)


class ThemeBytecodeCache(BytecodeCache):
	"""Shares compiled code across requests, never Template objects: jinja memoises a context-less
	`{% import %}` module on the Template, freezing the first request's lang, user and csrf token."""

	def __init__(self):
		self.buckets = LRUCache(200)

	def load_bytecode(self, bucket):
		cached = self.buckets.get(bucket.key)
		if cached and cached[0] == bucket.checksum:
			bucket.code = cached[1]

	def dump_bytecode(self, bucket):
		self.buckets[bucket.key] = (bucket.checksum, bucket.code)


theme_bytecode_caches = {}


def get_theme_bytecode_cache():
	# Keyed per site: theme dirs are bench-wide paths, so keying on those alone shares one cache.
	site = getattr(frappe.local, "site", None)
	bytecode_cache = theme_bytecode_caches.get(site)
	if bytecode_cache is None:
		bytecode_cache = ThemeBytecodeCache()
		theme_bytecode_caches[site] = bytecode_cache
	return bytecode_cache


def get_theme_environment(jenv, theme_dirs):
	# Built fresh per request, never cached: a jinja overlay holds a reference to jenv.globals, which
	# carries THIS request's user, form_dict, lang and csrf token.
	theme_env = jenv.overlay(loader=ThemeFallbackLoader(theme_dirs, jenv.loader))
	theme_env.auto_reload = bool(frappe.conf.get("developer_mode") or frappe._dev_server)
	theme_env.bytecode_cache = get_theme_bytecode_cache()
	return theme_env


def build_base_context(match):
	localization = get_localization()
	context = frappe._dict(is_rtl=localization.language.direction == "rtl", localization=localization)

	if match:
		apply_route_groups(match, context)

	apply_website_settings(context)
	context.shop_name = get_shop_details(localization).name or context.app_name
	context.theme = get_shop_theme_settings()
	context.commera_header_content = render_storefront_header(localization)
	context.commera = commera.sdk
	apply_website_context_hooks(context)

	return context


def _load_guest_website_settings() -> tuple[dict, str, str | None]:
	ws = dict(get_website_settings())
	# Its `url` is the site address, which would hide the url() Jinja global.
	ws.pop("url", None)
	if isinstance(ws.get("boot"), dict) and isinstance(ws["boot"].get("time_zone"), dict):
		tz = ws["boot"]["time_zone"]
		ws["boot"] = {**ws["boot"], "time_zone": {**tz, "user": tz.get("system")}}
	settings = frappe.client_cache.get_doc("Website Settings")
	return ws, settings.app_name or DEFAULT_APP_NAME, settings.app_logo


def _can_reuse_guest_website_settings() -> bool:
	user = frappe.session.user
	if user == "Guest":
		return True
	if user == "Administrator":
		return False
	return frappe.get_cached_value("User", user, "user_type") == "Website User"


def apply_website_settings(context):
	context.app_name = DEFAULT_APP_NAME
	context.app_logo = None
	context.boot = {}

	try:
		if _can_reuse_guest_website_settings():
			from commera.storefront.cache import get_l1_epoch_cached

			ws, app_name, app_logo = get_l1_epoch_cached(
				"website_settings_guest",
				(frappe.local.lang or "en",),
				("shop", "theme"),
				_load_guest_website_settings,
				ttl=60,
			)
			context.update(ws)
			context.read_only_mode = frappe.flags.read_only
			if frappe.session.user != "Guest" and isinstance(context.get("boot"), dict):
				user_tz = frappe.get_cached_value("User", frappe.session.user, "time_zone")
				if user_tz:
					boot = {**context["boot"]}
					boot["time_zone"] = {**boot.get("time_zone", {}), "user": user_tz}
					context["boot"] = boot
			context.app_name = app_name
			context.app_logo = app_logo
			return

		# Also fills context.boot; never call get_boot_data() on top of this.
		context.update(get_website_settings())
		# Its `url` is the site address, which would hide the url() Jinja global.
		context.pop("url", None)

		# get_website_settings() leaves out the branding fields a theme renders the brand from.
		settings = frappe.client_cache.get_doc("Website Settings")
		context.app_name = settings.app_name or DEFAULT_APP_NAME
		context.app_logo = settings.app_logo
	except frappe.DoesNotExistError:
		# Only missing mid-install; a broader except wrote an Error Log row per anonymous page view.
		pass


def apply_route_groups(match, context):
	groups = match.groupdict() or {}
	if not groups:
		return

	# Merged into form_dict too, so a www controller reading form_dict.get("route") still works.
	context.update(groups)
	frappe.local.form_dict.update(groups)


def apply_website_context_hooks(context):
	for hook_method in frappe.get_hooks("update_website_context"):
		values = frappe.get_attr(hook_method)(context)
		if values:
			context.update(values)


def get_theme_not_found_html(path):
	"""The active theme's 404 page for `path`, or None when no theme is active or it has no 404 page."""
	theme_context = get_render_theme_context()
	if not theme_context["theme_name"] or not find_theme_file(theme_context["dirs"], NOT_FOUND_TEMPLATE):
		return None
	renderer = ThemePageRenderer(path)
	renderer.theme_dirs = theme_context["dirs"]
	return renderer.get_not_found_html()
