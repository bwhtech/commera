# Copyright (c) 2026, ivend and Contributors
# Theme engine tests: name validation, path containment, inheritance, asset resolution, routing.

import json
import os
import re
import shutil
import tempfile
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils.jinja import get_jenv
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

import commera.sdk
from commera.api.admin.theme import get_theme_settings_doctype
from commera.localization.currency_signs import get_currency_symbol
from commera.platform.store_config import get_store_currency
from commera.shop_themes.doctype.shop_theme.shop_theme import (
	build_theme_context,
	clear_theme_cache,
	get_contained_path,
	get_theme_names,
	is_within_directory,
	render_theme_context,
	validate_theme_name,
)
from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import (
	build_compiled_routes,
	seed_default_routes,
)
from commera.shop_themes.jinja_helpers import (
	format_shop_theme_css,
	shop_theme_asset_url,
	shop_theme_config,
)
from commera.shop_themes.sections import get_image_url
from commera.shop_themes.theme_resolver import (
	ThemePageRenderer,
	build_base_context,
	find_theme_file,
	get_theme_bytecode_cache,
	get_theme_environment,
	get_theme_not_found_html,
	is_dynamic_page,
	match_route,
	theme_bytecode_caches,
)
from commera.tests.test_localization import use_storefront_languages

APP_PATH = frappe.get_app_path("commera")
STOREFRONT_CONFIG_PATTERN = re.compile(r"window\.commera_storefront_config = (.*);")


def get_storefront_config(header_content: str) -> dict:
	return json.loads(STOREFRONT_CONFIG_PATTERN.search(header_content).group(1))


THEMES_ROOT = os.path.join(APP_PATH, "themes")
BASE_THEME = "Shop Base Theme"
CHILD_THEME = "ZZ Child Theme"


def insert_child_theme() -> None:
	"""A Classic theme with a record but no folder, so every page and asset comes from its parent."""
	if frappe.db.exists("Shop Theme", CHILD_THEME):
		return
	frappe.get_doc(
		doctype="Shop Theme",
		name=CHILD_THEME,
		theme_name=CHILD_THEME,
		theme_type="Classic",
		parent_theme=BASE_THEME,
		is_standard=1,
	).db_insert()


class UnitTestShopTheme(UnitTestCase):
	def test_theme_name_pattern_rejects_path_separators(self):
		self.assertRaises(frappe.ValidationError, validate_theme_name, "../etc/passwd")
		self.assertRaises(frappe.ValidationError, validate_theme_name, "foo/bar")

	def test_theme_name_pattern_accepts_letters_numbers_spaces_hyphens_underscores(self):
		validate_theme_name("Commera Standard")
		validate_theme_name("shop-default_theme 2")

	def test_is_within_directory_rejects_sibling_prefix_directories(self):
		self.assertFalse(is_within_directory("/tmp/themes/foo", "/tmp/themes/foo_evil"))
		self.assertTrue(is_within_directory("/tmp/themes/foo", "/tmp/themes/foo/pages/x.html"))

	def test_is_within_directory_rejects_traversal(self):
		self.assertFalse(is_within_directory("/tmp/themes/foo", "/tmp/themes/foo/../foo_evil/x"))

	def test_get_contained_path_throws_on_escape(self):
		self.assertRaises(frappe.ValidationError, get_contained_path, "/tmp/themes/foo", "..", "foo_evil")

	def test_find_theme_file_containment_checks_every_candidate(self):
		self.assertIsNone(find_theme_file(["/tmp/themes/foo"], "../foo_evil/secret.py"))


class IntegrationTestShopTheme(IntegrationTestCase):
	def test_get_theme_names_walks_child_first_and_guards_cycles(self):
		names = get_theme_names(CHILD_THEME)
		self.assertEqual(names, [CHILD_THEME, BASE_THEME])

	def setUp(self):
		insert_child_theme()
		self.settings = frappe.get_single("Shop Theme Settings")
		self.original_active_theme = self.settings.active_theme
		self.original_dynamic_pages_enabled = self.settings.dynamic_pages_enabled

	def tearDown(self):
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", self.original_active_theme)
		frappe.db.set_single_value(
			"Shop Theme Settings", "dynamic_pages_enabled", self.original_dynamic_pages_enabled
		)
		frappe.clear_cache()

	def activate(self, theme_name):
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", theme_name)
		frappe.clear_cache()

	def test_a_theme_name_that_scrubs_onto_an_existing_theme_is_rejected(self):
		# Validated without inserting: after_insert scaffolds real directories under the app.
		collision = frappe.new_doc("Shop Theme", theme_name="Shop-Base-Theme")
		self.assertRaises(frappe.ValidationError, collision.validate)

	def test_a_theme_validates_against_its_own_slug(self):
		frappe.get_doc("Shop Theme", BASE_THEME).validate()

	def test_build_theme_context_resolves_the_inheritance_chain_and_dirs(self):
		context = build_theme_context(CHILD_THEME)
		self.assertEqual(context["names"], [CHILD_THEME, BASE_THEME])
		self.assertTrue(all(os.path.isdir(theme_dir) for theme_dir in context["dirs"]))

	def test_build_theme_context_is_empty_for_no_theme(self):
		context = build_theme_context(None)
		self.assertIsNone(context["theme_name"])
		self.assertEqual(context["dirs"], [])

	def test_asset_url_falls_back_to_the_active_child_theme_not_the_root_ancestor(self):
		self.activate(CHILD_THEME)
		url = shop_theme_asset_url("no/such/file.css")
		self.assertIn("/themes/zz_child_theme/", url)
		self.assertNotIn("/themes/shop_base_theme/", url)

	def test_asset_url_resolves_an_asset_owned_by_the_parent_base_theme(self):
		self.activate(CHILD_THEME)
		url = shop_theme_asset_url("images/placeholder.svg")
		self.assertIn("/themes/shop_base_theme/images/placeholder.svg", url)

	def test_asset_url_carries_the_file_version_so_a_changed_asset_is_fetched_again(self):
		self.activate(CHILD_THEME)
		path = os.path.join(
			frappe.get_app_path("commera"), "public", "themes", "shop_base_theme", "images", "placeholder.svg"
		)
		url = shop_theme_asset_url("images/placeholder.svg")
		self.assertTrue(url.endswith(f"placeholder.svg?v={int(os.path.getmtime(path))}"))

	def test_a_theme_image_finds_a_file_uploaded_after_the_first_render(self):
		context = build_theme_context(CHILD_THEME)
		path = f"/files/theme-image-{frappe.generate_hash(length=8)}.txt"
		self.assertIsNone(get_image_url(context, path))

		file_path = frappe.get_site_path("public", path.lstrip("/"))
		with open(file_path, "w") as file:
			file.write("image")
		self.addCleanup(os.remove, file_path)
		self.assertEqual(get_image_url(context, path), path)

	def test_asset_url_is_empty_with_no_active_theme(self):
		self.activate(None)
		self.assertEqual(shop_theme_asset_url("images/placeholder.svg"), "")

	def test_theme_config_returns_empty_dict_when_theme_has_no_settings_doctype(self):
		self.activate("Shop Base Theme")
		self.assertEqual(shop_theme_config(), frappe._dict())

	def test_theme_config_returns_the_settings_single_for_the_active_theme(self):
		self.activate("Commera Standard")
		config = shop_theme_config()
		self.assertEqual(config.doctype, "Commera Standard Settings")

	def seeded_route_patterns(self):
		return sorted(row.url_pattern for row in frappe.get_single("Shop Theme Settings").routes)

	def test_route_table_compiles_and_matches_named_groups(self):
		# after_install seeds these, but the site may have been installed before they shipped.
		seed_default_routes()
		compiled = build_compiled_routes()
		matched_route, match = match_route(compiled["routes"], "products/some-slug")
		self.assertIsNotNone(matched_route)
		self.assertEqual(matched_route["template_path"], "pages/products/details.html")
		self.assertEqual(match.group("route"), "some-slug")

	def test_route_patterns_match_the_path_without_its_language_prefix(self):
		# A test site may still hold the routes from before the language patch.
		settings = frappe.get_single("Shop Theme Settings")
		settings.set("routes", [])
		settings.save(ignore_permissions=True)
		seed_default_routes()

		routes = build_compiled_routes()["routes"]

		self.assertEqual(match_route(routes, "")[0]["template_path"], "pages/index.html")
		self.assertEqual(match_route(routes, "products")[0]["template_path"], "pages/products/list.html")
		self.assertIsNone(match_route(routes, "en/products/shoe")[0])
		self.assertIn(r"^products$", self.seeded_route_patterns())

	def test_route_table_no_match_for_unknown_path(self):
		seed_default_routes()
		compiled = build_compiled_routes()
		matched_route, _match = match_route(compiled["routes"], "not-a-real-route")
		self.assertIsNone(matched_route)

	def test_the_login_and_signup_routes_render_from_a_theme_that_ships_them(self):
		seed_default_routes()
		theme_dir = tempfile.mkdtemp(prefix="shop_theme_account_")
		self.addCleanup(shutil.rmtree, theme_dir)
		os.makedirs(os.path.join(theme_dir, "pages", "account"))
		for page in ("login", "signup"):
			with open(os.path.join(theme_dir, "pages", "account", f"{page}.html"), "w") as page_file:
				page_file.write(page)

		use_storefront_languages(self, "en", published=("en", "ar"))
		theme_context = {"theme_name": "Account Probe", "dirs": [theme_dir]}
		with patch("commera.shop_themes.theme_resolver.get_render_theme_context", return_value=theme_context):
			for path in ("en/account/login", "ar/account/signup"):
				renderer = ThemePageRenderer(path)
				self.assertTrue(renderer.can_render(), path)
				self.assertEqual(renderer.template_path, f"pages/account/{path.rsplit('/', 1)[-1]}.html")
				self.assertFalse(renderer.requires_auth)

	def test_a_classic_theme_leaves_the_login_and_signup_routes_to_stock_routing(self):
		seed_default_routes()
		self.activate(CHILD_THEME)
		for path in ("en/account/login", "en/account/signup"):
			self.assertFalse(ThemePageRenderer(path).can_render(), path)

	def test_invalid_regex_in_a_route_throws_on_save(self):
		settings = frappe.get_single("Shop Theme Settings")
		settings.append("routes", {"url_pattern": "(unterminated", "template_path": "pages/x.html"})
		self.assertRaises(frappe.ValidationError, settings.save)

	def test_reserved_route_patterns_and_invalid_templates_are_rejected_on_save(self):
		bad_routes = [
			{"url_pattern": r"^login$", "template_path": "pages/index.html", "requires_auth": 0},
			{"url_pattern": r"^app/.*$", "template_path": "pages/index.html", "requires_auth": 0},
			{"url_pattern": r"^private/catalogue$", "template_path": "pages/index.html", "requires_auth": 0},
			{"url_pattern": r"^api/method/ping$", "template_path": "pages/index.html", "requires_auth": 0},
			{"url_pattern": r"^(?:api|blog)/post$", "template_path": "pages/index.html", "requires_auth": 0},
			{"url_pattern": r"^.*$", "template_path": "pages/index.html", "requires_auth": 0},
			{"url_pattern": r"^promo$", "template_path": "components/base.html", "requires_auth": 0},
			{"url_pattern": r"^promo$", "template_path": "pages/../components/base.html", "requires_auth": 0},
			{"url_pattern": r"^promo$", "template_path": "pages/index.py", "requires_auth": 0},
			{"url_pattern": r"^promo$", "template_path": "pages/account/dashboard.html", "requires_auth": 0},
			{"url_pattern": r"^promo$", "template_path": "pages/b2b/apply.html", "requires_auth": 0},
		]
		for row in bad_routes:
			with self.subTest(row=row):
				settings = frappe.get_single("Shop Theme Settings")
				settings.append("routes", row)
				self.assertRaises(frappe.ValidationError, settings.save)
				settings.reload()

	def test_match_route_never_matches_reserved_first_segments(self):
		routes = [
			{"pattern": re.compile(r"^login$"), "template_path": "pages/index.html", "requires_auth": False}
		]
		matched, _match = match_route(routes, "login")
		self.assertIsNone(matched)

	def test_complex_or_overlong_route_patterns_are_rejected_on_save(self):
		bad_patterns = [
			r"^(a+)+$",
			r"^(a*)*$",
			r"^([a-z]+)+$",
			r"^(a|aa)+$",
			r"^(\w+)/\1$",
			r"^.+.*$",
			r"^a{1000}$",
			"^" + "a" * 201 + "$",
		]
		for pattern in bad_patterns:
			with self.subTest(pattern=pattern):
				settings = frappe.get_single("Shop Theme Settings")
				settings.append("routes", {"url_pattern": pattern, "template_path": "pages/index.html"})
				self.assertRaises(frappe.ValidationError, settings.save)
				settings.reload()

	def test_renaming_a_theme_moves_app_folders_only_for_non_standard_themes_in_developer_mode(self):
		app_path = tempfile.mkdtemp(prefix="shop_theme_rename_")
		self.addCleanup(shutil.rmtree, app_path)
		self.addCleanup(frappe.db.rollback)

		def make_folders(slug):
			theme_dir = os.path.join(app_path, "themes", slug)
			public_dir = os.path.join(app_path, "public", "themes", slug)
			os.makedirs(theme_dir, exist_ok=True)
			os.makedirs(public_dir, exist_ok=True)
			return theme_dir, public_dir

		get_app_path = frappe.get_app_path
		patch_app_path = patch(
			"commera.shop_themes.doctype.shop_theme.shop_theme.frappe.get_app_path",
			side_effect=lambda app, *parts: app_path if not parts else get_app_path(app, *parts),
		)

		with self.subTest("production mode keeps app folders in place"):
			theme_dir, public_dir = make_folders("zz_prod_rename")
			doc = frappe.get_doc(
				doctype="Shop Theme",
				name="ZZ Prod Rename",
				theme_name="ZZ Prod Rename",
				theme_type="Classic",
				parent_theme=BASE_THEME,
				is_standard=0,
			)
			doc.db_insert()
			with patch.dict(frappe.conf, {"developer_mode": 0}), patch_app_path:
				frappe.rename_doc("Shop Theme", "ZZ Prod Rename", "ZZ Prod Renamed", force=True)
			self.assertTrue(os.path.isdir(theme_dir))
			self.assertTrue(os.path.isdir(public_dir))
			self.assertFalse(os.path.exists(os.path.join(app_path, "themes", "zz_prod_renamed")))

		with self.subTest("standard theme keeps shipped folders in developer mode"):
			theme_dir, public_dir = make_folders("zz_std_rename")
			doc = frappe.get_doc(
				doctype="Shop Theme",
				name="ZZ Std Rename",
				theme_name="ZZ Std Rename",
				theme_type="Classic",
				parent_theme=BASE_THEME,
				is_standard=1,
			)
			doc.db_insert()
			with (
				patch.dict(frappe.conf, {"developer_mode": 1}),
				patch_app_path,
				patch("commera.shop_themes.doctype.shop_theme.shop_theme.export_module_json"),
			):
				frappe.rename_doc("Shop Theme", "ZZ Std Rename", "ZZ Std Renamed", force=True)
			self.assertTrue(os.path.isdir(theme_dir))
			self.assertTrue(os.path.isdir(public_dir))
			self.assertFalse(os.path.exists(os.path.join(app_path, "themes", "zz_std_renamed")))

		with self.subTest("non-standard theme moves folders in developer mode"):
			theme_dir, public_dir = make_folders("zz_dev_rename")
			doc = frappe.get_doc(
				doctype="Shop Theme",
				name="ZZ Dev Rename",
				theme_name="ZZ Dev Rename",
				theme_type="Classic",
				parent_theme=BASE_THEME,
				is_standard=0,
			)
			doc.db_insert()
			with patch.dict(frappe.conf, {"developer_mode": 1}), patch_app_path:
				frappe.rename_doc("Shop Theme", "ZZ Dev Rename", "ZZ Dev Renamed", force=True)
			self.assertFalse(os.path.exists(theme_dir))
			self.assertFalse(os.path.exists(public_dir))
			self.assertTrue(os.path.isdir(os.path.join(app_path, "themes", "zz_dev_renamed")))
			self.assertTrue(os.path.isdir(os.path.join(app_path, "public", "themes", "zz_dev_renamed")))

	def test_seed_default_routes_is_idempotent_on_url_pattern(self):
		# Scoped to the settings' own rows, and compared as a list so a duplicated pattern shows up.
		seed_default_routes()
		patterns_before = self.seeded_route_patterns()

		seed_default_routes()

		self.assertEqual(self.seeded_route_patterns(), patterns_before)

	def test_seed_default_routes_never_reenables_dynamic_pages(self):
		frappe.db.set_single_value("Shop Theme Settings", "dynamic_pages_enabled", 0)
		seed_default_routes()
		self.assertEqual(frappe.db.get_single_value("Shop Theme Settings", "dynamic_pages_enabled"), 0)

	def test_is_dynamic_page_rejects_reserved_first_segments(self):
		settings = {"dynamic_pages_enabled": True}
		self.assertFalse(is_dynamic_page(settings, "api/method/x"))

	def test_is_dynamic_page_serves_any_unreserved_path(self):
		settings = {"dynamic_pages_enabled": True}
		self.assertTrue(is_dynamic_page(settings, "about"))
		self.assertTrue(is_dynamic_page(settings, "lookbook/summer"))
		self.assertFalse(is_dynamic_page(settings, ""))

	def test_is_dynamic_page_rejects_traversal_segments(self):
		# werkzeug percent-decodes before the renderer, so %2e%2e%2f arrives as ".." verbatim.
		settings = {"routes": [], "dynamic_pages_enabled": True}
		self.assertFalse(is_dynamic_page(settings, "../../../etc/passwd"))
		self.assertFalse(is_dynamic_page(settings, "about/.."))
		self.assertTrue(is_dynamic_page(settings, "about"))

	def test_is_dynamic_page_off_when_disabled(self):
		settings = {"dynamic_pages_enabled": False}
		self.assertFalse(is_dynamic_page(settings, "foo"))


class IntegrationTestThemeShadowAudit(IntegrationTestCase):
	"""A theme shipping its own copy of a shared include silently disconnects the menu/footer editors."""

	def is_one_line_passthrough(self, absolute_path, app_relative_path):
		# A bare {% include "templates/<same path>" %} delegates to the real file, so it is not a shadow.
		with open(absolute_path) as theme_file:
			content = theme_file.read().strip()
		expected = '{%% include "templates/%s" %%}' % app_relative_path
		return content == expected

	def test_no_theme_shadows_an_app_template(self):
		templates_root = os.path.join(APP_PATH, "templates")
		shadowed = []

		for theme_slug in os.listdir(THEMES_ROOT):
			theme_dir = os.path.join(THEMES_ROOT, theme_slug)
			if not os.path.isdir(theme_dir):
				continue
			for root, _dirs, files in os.walk(theme_dir):
				for filename in files:
					absolute_path = os.path.join(root, filename)
					relative_path = os.path.relpath(absolute_path, theme_dir)
					candidates = {relative_path}
					if relative_path.startswith("components" + os.sep):
						candidates.add(relative_path[len("components" + os.sep) :])
					for candidate in candidates:
						if not os.path.isfile(os.path.join(templates_root, candidate)):
							continue
						if self.is_one_line_passthrough(absolute_path, candidate):
							continue
						shadowed.append((theme_slug, relative_path))

		self.assertEqual(shadowed, [], f"Theme file(s) shadow an app template: {shadowed}")


class IntegrationTestThemeBaseContract(IntegrationTestCase):
	REQUIRED_BLOCKS = ("seo", "json_ld", "analytics_head", "analytics_events", "body", "head")

	def test_every_bundled_theme_base_defines_the_required_blocks(self):
		for theme_slug in os.listdir(THEMES_ROOT):
			base_path = os.path.join(THEMES_ROOT, theme_slug, "components", "base.html")
			if not os.path.isfile(base_path):
				continue
			with open(base_path) as base_file:
				source = base_file.read()
			for block_name in self.REQUIRED_BLOCKS:
				self.assertIsNotNone(
					re.search(r"\{%-?\s*block\s+" + block_name + r"\s*-?%\}", source),
					f"{theme_slug}/components/base.html is missing the required '{block_name}' block",
				)


class IntegrationTestThemeEnvironmentIsolation(IntegrationTestCase):
	"""The theme environment must carry THIS request's identity, never the first request's.
	A jinja overlay holds its globals dict, and jinja memoises a context-less {% import %} on the Template."""

	def setUp(self):
		self.theme_dir = tempfile.mkdtemp(prefix="shop_theme_isolation_")
		self.addCleanup(self.remove_theme_dir)
		os.makedirs(os.path.join(self.theme_dir, "components"))
		os.makedirs(os.path.join(self.theme_dir, "pages"))
		self.write_theme_file(
			"components/probe_macros.html",
			"{% macro identity() %}lang={{ frappe.lang }} user={{ frappe.session.user }}{% endmacro %}",
		)
		# Imported WITHOUT context — that is the import form jinja memoises and freezes.
		self.write_theme_file(
			"pages/probe.html",
			"{% import 'components/probe_macros.html' as probe %}"
			"top lang={{ frappe.lang }} user={{ frappe.session.user }} macro {{ probe.identity() }}",
		)
		self.original_lang = frappe.local.lang
		self.addCleanup(self.restore_request)

	def remove_theme_dir(self):
		for relative_path in ("components/probe_macros.html", "pages/probe.html"):
			os.remove(os.path.join(self.theme_dir, relative_path))
		for folder in ("components", "pages"):
			os.rmdir(os.path.join(self.theme_dir, folder))
		os.rmdir(self.theme_dir)

	def restore_request(self):
		frappe.set_user("Administrator")
		frappe.local.lang = self.original_lang

	def write_theme_file(self, relative_path, source):
		with open(os.path.join(self.theme_dir, relative_path), "w") as theme_file:
			theme_file.write(source)

	def render_as(self, user, lang):
		frappe.set_user(user)
		frappe.local.lang = lang
		# get_jenv() memoises on frappe.local; dropping it makes this call equal one fresh request.
		for local_key in ("jenv_restricted", "jenv_unrestricted"):
			if hasattr(frappe.local, local_key):
				delattr(frappe.local, local_key)

		renderer = ThemePageRenderer("probe")
		renderer.theme_dirs = [self.theme_dir]
		renderer.template_path = "pages/probe.html"
		return renderer.render_with_theme_loader(frappe._dict())

	def test_a_later_request_sees_its_own_user_and_lang_inside_a_contextless_macro(self):
		self.assertEqual(
			self.render_as("Administrator", "en"),
			"top lang=en user=Administrator macro lang=en user=Administrator",
		)
		self.assertEqual(
			self.render_as("Guest", "ar"),
			"top lang=ar user=Guest macro lang=ar user=Guest",
		)
		self.assertEqual(
			self.render_as("Administrator", "en"),
			"top lang=en user=Administrator macro lang=en user=Administrator",
		)

	def test_theme_environment_is_never_reused_across_requests(self):
		first_env = get_theme_environment(get_jenv(), [self.theme_dir])
		second_env = get_theme_environment(get_jenv(), [self.theme_dir])
		self.assertIsNot(first_env, second_env)
		self.assertIsNot(first_env.loader, second_env.loader)

	def test_theme_environment_globals_are_the_current_requests_globals(self):
		jenv = get_jenv()
		self.assertIs(get_theme_environment(jenv, [self.theme_dir]).globals, jenv.globals)

	def test_bytecode_cache_is_scoped_to_the_site(self):
		# Theme dirs resolve identically on every site, so an unkeyed cache would be bench-wide.
		original_site = frappe.local.site
		self.addCleanup(setattr, frappe.local, "site", original_site)

		own_cache = get_theme_bytecode_cache()
		frappe.local.site = "another-tenant.localhost"
		self.addCleanup(theme_bytecode_caches.pop, "another-tenant.localhost", None)
		self.assertIsNot(own_cache, get_theme_bytecode_cache())


class IntegrationTestThemeBaseContext(IntegrationTestCase):
	def test_base_context_does_not_mint_a_csrf_token(self):
		# get_csrf_token() here minted a throwaway token and made a themed page differ from an unthemed one.
		self.assertNotIn("csrf_token", build_base_context(None))

	def test_base_context_loads_the_storefront_sdk(self):
		header_content = build_base_context(None).commera_header_content
		self.assertIn("window.commera_storefront_config", header_content)
		self.assertIn("commera-storefront.bundle", header_content)

	def test_storefront_config_follows_the_webmcp_setting(self):
		settings = frappe.get_single("Commera Settings")
		self.addCleanup(settings.db_set, "enable_webmcp", settings.enable_webmcp)

		settings.db_set("enable_webmcp", 1)
		config = get_storefront_config(build_base_context(None).commera_header_content)
		self.assertIs(config["webmcp"], True)
		self.assertEqual(config["language"], frappe.local.lang or "en")
		settings.db_set("enable_webmcp", 0)
		self.assertIs(get_storefront_config(build_base_context(None).commera_header_content)["webmcp"], False)

	def test_header_content_carries_each_session_its_own_csrf_token(self):
		session_data = frappe.local.session.data
		self.addCleanup(setattr, session_data, "csrf_token", session_data.get("csrf_token"))

		session_data.csrf_token = "shopper-one-token"
		self.assertIn('"csrf_token": "shopper-one-token"', build_base_context(None).commera_header_content)
		session_data.csrf_token = "shopper-two-token"
		self.assertIn('"csrf_token": "shopper-two-token"', build_base_context(None).commera_header_content)

	def test_header_content_knows_the_currency_of_every_enabled_selling_price_list(self):
		for currency, selling, enabled in (("SAR", 1, 1), ("AED", 0, 1), ("EUR", 1, 0)):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": f"Header Currency {currency} {frappe.generate_hash(length=6)}",
					"currency": currency,
					"selling": selling,
					"buying": int(not selling),
					"enabled": enabled,
				}
			).insert(ignore_permissions=True)
		frappe.local.request_cache.clear()

		config = get_storefront_config(build_base_context(None).commera_header_content)

		selling_currencies = frappe.get_all(
			"Price List", filters={"enabled": 1, "selling": 1}, pluck="currency", distinct=True
		)
		self.assertEqual(set(config["currency_symbols"]), {*selling_currencies, get_store_currency()})
		self.assertEqual(config["currency_symbols"]["SAR"], "\u20c1")
		self.assertNotIn("AED", config["currency_symbols"])
		self.assertNotIn("EUR", config["currency_symbols"])
		self.assertEqual(config["store_currency"], get_store_currency())
		self.assertEqual(
			config["currency_symbols"][get_store_currency()], get_currency_symbol(get_store_currency())
		)

	def test_header_content_does_not_mint_a_csrf_token_for_a_guest(self):
		session_data = frappe.local.session.data
		self.addCleanup(setattr, session_data, "csrf_token", session_data.get("csrf_token"))

		session_data.csrf_token = None
		self.assertIn('"csrf_token": null', build_base_context(None).commera_header_content)
		self.assertIsNone(session_data.csrf_token)

	def test_base_context_gives_the_frame_the_sdk_as_commera(self):
		self.assertIs(build_base_context(None).commera, commera.sdk)


class IntegrationTestThemedRendering(IntegrationTestCase):
	def setUp(self):
		self.settings = frappe.get_single("Shop Theme Settings")
		self.original_active_theme = self.settings.active_theme

	def tearDown(self):
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", self.original_active_theme)
		frappe.clear_cache()

	def activate(self, theme_name):
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", theme_name)
		frappe.clear_cache()

	def test_an_app_macro_renders_the_same_with_and_without_a_theme(self):
		from commera.shop_themes.render import render_themed_template

		card_context = {
			"image": "/files/sample.jpg",
			"brand": "Sample",
			"product_name": "Sample Product",
			"formatted_price": 100.0,
			"original_price": 0,
			"discount": 0,
		}

		template = (
			'{% from "templates/macros/item_card.html" import item_card %}'
			"{{ item_card(image, brand, product_name, formatted_price, original_price, discount) }}"
		)
		for theme in (None, BASE_THEME):
			with self.subTest(theme=theme):
				self.activate(theme)
				html = render_themed_template(template, card_context)
				self.assertIn("Sample Product", html)
				self.assertIn("sample.jpg", html)

	def test_og_card_still_renders_with_no_active_theme(self):
		from commera.shop_themes.render import render_themed_template

		self.activate(None)
		html = render_themed_template("<html><body>{{ label }}</body></html>", {"label": "card"})
		self.assertIn("card", html)

	def test_render_themed_template_falls_back_when_theme_has_no_dirs(self):
		from commera.shop_themes.render import render_themed_template

		self.activate(CHILD_THEME)
		html = render_themed_template("<html><body>{{ label }}</body></html>", {"label": "card"})
		self.assertIn("card", html)


class IntegrationTestThemedNotFound(IntegrationTestCase):
	def setUp(self):
		self.theme_dir = tempfile.mkdtemp(prefix="shop_theme_not_found_")
		self.addCleanup(shutil.rmtree, self.theme_dir)
		os.makedirs(os.path.join(self.theme_dir, "pages"))
		self.write_theme_file("pages/probe.html", "found")
		self.write_theme_file(
			"pages/probe.py",
			"import frappe\n\n\ndef get_context(context):\n\traise frappe.DoesNotExistError\n",
		)

	def write_theme_file(self, relative_path, source):
		with open(os.path.join(self.theme_dir, relative_path), "w") as theme_file:
			theme_file.write(source)

	def render_probe(self):
		renderer = ThemePageRenderer("en/probe")
		renderer.theme_dirs = [self.theme_dir]
		renderer.template_path = "pages/probe.html"
		return renderer.render()

	def test_a_missing_record_renders_the_theme_404_uncached(self):
		self.write_theme_file("pages/404.html", "theme not found")

		response = self.render_probe()

		self.assertEqual(response.status_code, 404)
		self.assertEqual(response.headers["Cache-Control"], "no-store")
		self.assertEqual(response.get_data(as_text=True), "theme not found")

	def test_a_theme_without_404_html_leaves_the_miss_to_frappe(self):
		with self.assertRaises(frappe.DoesNotExistError):
			self.render_probe()

	def test_unknown_routes_get_the_active_theme_404(self):
		theme_context = {"theme_name": "Probe", "dirs": [self.theme_dir]}
		with patch("commera.shop_themes.theme_resolver.get_render_theme_context", return_value=theme_context):
			self.assertIsNone(get_theme_not_found_html("/en/nope"))
			self.write_theme_file("pages/404.html", "theme not found")
			self.assertEqual(get_theme_not_found_html("/en/nope"), "theme not found")

	def test_a_guest_on_an_account_page_is_sent_to_the_theme_login(self):
		os.makedirs(os.path.join(self.theme_dir, "pages", "account"))
		use_storefront_languages(self, "en", published=("en", "ar"))
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		frappe.local.request = Request(EnvironBuilder(path="/ar/account/orders").get_environ())
		renderer = ThemePageRenderer("account/orders")
		renderer.theme_dirs = [self.theme_dir]
		renderer.requires_auth = True
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

		with self.assertRaises(frappe.PermissionError):
			renderer.render()
		self.write_theme_file("pages/account/login.html", "login")
		with self.assertRaises(frappe.Redirect):
			renderer.render()
		self.assertEqual(frappe.flags.redirect_location, "/ar/account/login?redirect-to=/ar/account/orders")


class IntegrationTestThemeSettingsContext(IntegrationTestCase):
	settings_doctype = "Test Theme Settings Context"

	def setUp(self):
		frappe.get_doc(
			{
				"doctype": "DocType",
				"name": self.settings_doctype,
				"module": "Shop Themes",
				"custom": 1,
				"issingle": 1,
				"fields": [
					{"fieldname": "tagline", "fieldtype": "Data", "label": "Tagline"},
					{"fieldname": "style_tab", "fieldtype": "Tab Break", "label": "Style"},
					{"fieldname": "accent_color", "fieldtype": "Color", "label": "Accent"},
					{"fieldname": "body_font", "fieldtype": "Data", "label": "Body Font"},
					{"fieldname": "font_weight", "fieldtype": "Int", "label": "Font Weight"},
					{"fieldname": "card_radius", "fieldtype": "Data", "label": "Card Radius"},
					{
						"fieldname": "card_shadows",
						"fieldtype": "Table",
						"label": "Card Shadows",
						"options": "Has Role",
					},
					{"fieldname": "other_tab", "fieldtype": "Tab Break", "label": "Other"},
					{"fieldname": "footer_note", "fieldtype": "Data", "label": "Footer Note"},
				],
				"permissions": [{"role": "System Manager", "read": 1, "write": 1}],
			}
		).insert()
		self.save_settings(
			accent_color="#0f766e",
			body_font='"Inter Tight", sans-serif',
			font_weight=600,
			card_radius="1.5rem",
			tagline="Hi",
			footer_note="Bye",
		)
		self.original_active_theme = frappe.db.get_single_value("Shop Theme Settings", "active_theme")
		insert_child_theme()
		frappe.db.set_value("Shop Theme", BASE_THEME, "theme_settings", self.settings_doctype)
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", CHILD_THEME)
		frappe.clear_cache()
		self.addCleanup(self.restore)

	def restore(self):
		frappe.db.rollback()
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", self.original_active_theme)
		frappe.clear_cache()

	def save_settings(self, **values):
		settings = frappe.get_doc(self.settings_doctype)
		settings.update(values)
		settings.save()

	def test_a_child_without_settings_falls_back_to_its_parents(self):
		self.assertEqual(build_theme_context(CHILD_THEME)["settings_doctype"], self.settings_doctype)
		self.assertEqual(get_theme_settings_doctype(CHILD_THEME), self.settings_doctype)

	def test_a_child_with_settings_uses_its_own(self):
		frappe.db.set_value("Shop Theme", CHILD_THEME, "theme_settings", "Commera Standard Settings")
		clear_theme_cache()
		self.assertEqual(build_theme_context(CHILD_THEME)["settings_doctype"], "Commera Standard Settings")

	def test_a_settings_doctype_that_is_not_installed_falls_through_to_the_parent(self):
		frappe.db.set_value("Shop Theme", CHILD_THEME, "theme_settings", "No Such Theme Settings")
		self.assertEqual(build_theme_context(CHILD_THEME)["settings_doctype"], self.settings_doctype)

	def test_a_classic_page_gets_the_settings_as_theme(self):
		context = build_base_context(None)
		self.assertEqual(context.theme.tagline, "Hi")
		self.assertEqual(context.theme.font_weight, 600)

	def test_every_style_tab_field_becomes_a_css_variable_as_typed(self):
		self.assertEqual(
			format_shop_theme_css(),
			'<style id="shop-theme-settings">:root{--theme-accent-color: #0f766e; '
			'--theme-body-font: "Inter Tight", sans-serif; --theme-font-weight: 600; '
			"--theme-card-radius: 1.5rem;}</style>",
		)

	def test_values_that_could_break_out_of_the_style_tag_are_dropped(self):
		self.save_settings(
			accent_color="</style><script>alert(1)</script>",
			body_font="Inter; } body { display: none",
			card_radius="1rem /* x",
		)
		self.assertEqual(
			format_shop_theme_css(),
			'<style id="shop-theme-settings">:root{--theme-font-weight: 600;}</style>',
		)

	def test_a_theme_without_settings_emits_no_style(self):
		frappe.db.set_value("Shop Theme", "Shop Base Theme", "theme_settings", None)
		clear_theme_cache()
		self.assertEqual(format_shop_theme_css(), "")
		self.assertEqual(build_base_context(None).theme, frappe._dict())

	def test_pages_sections_and_blocks_of_a_previewed_sections_theme_see_theme(self):
		theme_dir = tempfile.mkdtemp(prefix="shop_theme_settings_")
		self.addCleanup(shutil.rmtree, theme_dir)
		theme_files = {
			"pages/probe.html": "page={{ theme.tagline }} {{ render_layout('probe') }}",
			"sections/probe.html": (
				"section={{ theme.tagline }}{% for block in section.blocks %} block={{ theme.tagline }}{% endfor %}"
			),
			"sections/probe.json": json.dumps({"blocks": {"item": {}}}),
			"layouts/probe.json": json.dumps(
				{"sections": [{"id": "one", "type": "probe", "blocks": [{"id": "two", "type": "item"}]}]}
			),
		}
		for relative_path, source in theme_files.items():
			os.makedirs(os.path.join(theme_dir, os.path.dirname(relative_path)), exist_ok=True)
			with open(os.path.join(theme_dir, relative_path), "w") as theme_file:
				theme_file.write(source)

		previewed_theme = {
			"theme_name": "Test Theme Settings Probe",
			"theme_type": "Sections",
			"names": ["Test Theme Settings Probe"],
			"dirs": [theme_dir],
			"apps": {"Test Theme Settings Probe": "commera"},
			"settings_doctype": self.settings_doctype,
		}
		frappe.db.set_value("Shop Theme", "Shop Base Theme", "theme_settings", None)
		clear_theme_cache()
		with render_theme_context(previewed_theme):
			renderer = ThemePageRenderer("probe")
			renderer.theme_dirs = [theme_dir]
			renderer.template_path = "pages/probe.html"
			html = renderer.render_with_theme_loader(build_base_context(None))

		self.assertEqual(html, "page=Hi section=Hi block=Hi")


class IntegrationTestCreateThemeSettings(IntegrationTestCase):
	def test_the_settings_single_is_created_linked_and_raises_no_messages(self):
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.db.rollback)
		frappe.local.message_log = []
		with patch.dict(frappe.conf, {"developer_mode": 0}):
			frappe.get_doc("Shop Theme", "Shop Base Theme").create_theme_settings()

		self.assertEqual(
			frappe.db.get_value("Shop Theme", "Shop Base Theme", "theme_settings"), "Shop Base Theme Settings"
		)
		self.assertTrue(frappe.db.get_value("DocType", "Shop Base Theme Settings", "issingle"))
		self.assertTrue(frappe.get_meta("Shop Base Theme Settings").get_field("style_tab"))
		self.assertEqual(frappe.local.message_log, [])

	def test_the_link_is_written_to_the_theme_file_in_developer_mode(self):
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.db.rollback)
		shop_theme = "commera.shop_themes.doctype.shop_theme.shop_theme"
		with (
			patch.dict(frappe.conf, {"developer_mode": 1}),
			patch(f"{shop_theme}.create_theme_settings_doctype"),
			patch(f"{shop_theme}.export_module_json") as export,
		):
			frappe.get_doc("Shop Theme", "Shop Base Theme").create_theme_settings()

		exported = export.call_args.args[0]
		self.assertEqual(exported.theme_settings, "Shop Base Theme Settings")
