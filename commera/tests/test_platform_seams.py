import ast
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

REPO_ROOT = Path(__file__).resolve().parents[2]


def _imported_commera_modules(rel_path: str) -> set[str]:
	source = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
	tree = ast.parse(source, filename=rel_path)
	modules: set[str] = set()
	for node in ast.walk(tree):
		if isinstance(node, ast.Import):
			for alias in node.names:
				if alias.name == "commera" or alias.name.startswith("commera."):
					modules.add(alias.name)
		elif isinstance(node, ast.ImportFrom) and node.module:
			if node.module == "commera" or node.module.startswith("commera."):
				modules.add(node.module)
				for alias in node.names:
					modules.add(f"{node.module}.{alias.name}")
	return modules


class TestStoreConfigSeam(IntegrationTestCase):
	def test_store_config_is_a_zero_commera_import_leaf(self):
		self.assertEqual(_imported_commera_modules("commera/platform/store_config.py"), set())

	def test_store_config_exposes_constants_and_company_currency_helpers(self):
		from commera.platform import store_config

		self.assertEqual(store_config.IN_CLAUSE_CHUNK_SIZE, 1000)
		self.assertEqual(store_config.CURRENCY_SIGNS, {"SAR": "\u20c1", "AED": "\u20c3"})

		company = store_config.get_store_company()
		self.assertTrue(company)
		currency = store_config.get_store_currency()
		self.assertTrue(currency)
		self.assertEqual(store_config.get_store_currency(company), currency)

		selling = store_config.get_selling_currencies()
		self.assertIsInstance(selling, set)
		self.assertIn(currency, selling)

		# Doc-event signature compatibility (including 5-arg after_rename).
		store_config.clear_selling_currencies_cache(None, "on_update")
		store_config.clear_selling_currencies_cache(None, "after_rename", "old", "new", False)

	def test_core_exposes_get_cart_quotation_and_uses_store_config_company(self):
		from commera import core

		self.assertTrue(callable(core.get_cart_quotation))

		core_source = (REPO_ROOT / "commera/core.py").read_text(encoding="utf-8")
		self.assertIn("commera.platform.store_config", _imported_commera_modules("commera/core.py"))
		self.assertNotIn('"Global Defaults", "Global Defaults", "default_company"', core_source)


class TestAnalyticsQueriesSeam(IntegrationTestCase):
	def test_analytics_queries_has_zero_api_imports(self):
		imports = _imported_commera_modules("commera/analytics/queries.py")
		api_imports = {mod for mod in imports if mod == "commera.api" or mod.startswith("commera.api.")}
		self.assertEqual(api_imports, set())

	def test_admin_analytics_and_reports_do_not_import_analytics_dashboard(self):
		targets = (
			"commera/api/admin/analytics.py",
			"commera/commera/report/product_conversion/product_conversion.py",
			"commera/commera/report/top_selling_products/top_selling_products.py",
		)
		for rel_path in targets:
			imports = _imported_commera_modules(rel_path)
			dashboard_imports = {mod for mod in imports if mod.startswith("commera.api.analytics_dashboard")}
			self.assertEqual(dashboard_imports, set(), f"{rel_path} still imports analytics_dashboard")

		dashboard_imports = _imported_commera_modules("commera/api/analytics_dashboard.py")
		admin_imports = {mod for mod in dashboard_imports if mod.startswith("commera.api.admin")}
		self.assertEqual(admin_imports, set(), "analytics_dashboard.py still imports commera.api.admin")

	def test_analytics_queries_exposes_and_runs_shared_helpers_and_queries(self):
		from commera.analytics import queries

		for name in (
			"FUNNEL_STAGES",
			"get_window",
			"get_previous_window",
			"get_rate",
			"get_days",
			"in_window",
			"is_provider_configured",
			"get_period_kpis",
			"get_funnel",
			"get_landing_pages",
			"get_stock_movement",
			"get_top_products",
			"get_product_engagement",
		):
			self.assertTrue(hasattr(queries, name), f"Missing {name} on commera.analytics.queries")

		self.assertEqual(queries.get_rate(1, 4), 25.0)
		self.assertEqual(queries.get_rate(1, 0), 0.0)
		start, end = queries.get_window("2026-01-01", "2026-01-07")
		self.assertEqual((str(start), str(end)), ("2026-01-01", "2026-01-08"))
		prev_from, prev_to = queries.get_previous_window("2026-01-01", "2026-01-07")
		self.assertEqual((str(prev_from), str(prev_to)), ("2025-12-25", "2025-12-31"))

		self.assertIn("stages", queries.get_funnel("2026-01-01", "2026-01-07"))
		self.assertIsInstance(queries.get_landing_pages("2026-01-01", "2026-01-07"), list)
		self.assertIn("labels", queries.get_stock_movement("2026-01-01", "2026-01-07"))
		self.assertIsInstance(queries.get_top_products("2026-01-01", "2026-01-07"), list)
		self.assertIsInstance(queries.get_product_engagement("2026-01-01", "2026-01-07"), list)
		self.assertIn("orders", queries.get_period_kpis("2026-01-01", "2026-01-07"))


class TestSitemapAndRolesSeams(IntegrationTestCase):
	def test_sitemap_module_has_zero_www_imports_and_owns_segment_helpers(self):
		imports = _imported_commera_modules("commera/discovery/sitemap.py")
		www_imports = {mod for mod in imports if mod == "commera.www" or mod.startswith("commera.www.")}
		self.assertEqual(www_imports, set())

		for rel_path in ("commera/discovery/llms_txt.py", "commera/sdk/shop.py"):
			caller_imports = _imported_commera_modules(rel_path)
			caller_www = {
				mod for mod in caller_imports if mod == "commera.www" or mod.startswith("commera.www.")
			}
			self.assertEqual(caller_www, set(), f"{rel_path} still imports commera.www")

		from commera.discovery import sitemap

		self.assertEqual(set(sitemap.SEGMENT_CONFIG), {"products", "collections", "pages"})
		self.assertEqual(
			sitemap.get_segment_filters(sitemap.SEGMENT_CONFIG["products"]),
			{"is_published": 1, "noindex": 0, "route": ["is", "set"]},
		)
		self.assertGreater(sitemap.get_urls_per_page(), 0)

	def test_has_app_permission_lives_in_roles_and_storefront_modules_drop_api_permission(self):
		from commera.api import permission
		from commera.platform import roles

		self.assertIs(permission.has_app_permission, roles.has_app_permission)
		self.assertTrue(roles.has_app_permission("Administrator"))
		self.assertFalse(roles.has_app_permission("Guest"))

		for rel_path in ("commera/storefront/access.py", "commera/storefront/cache.py"):
			imports = _imported_commera_modules(rel_path)
			perm_imports = {mod for mod in imports if mod.startswith("commera.api.permission")}
			self.assertEqual(perm_imports, set(), f"{rel_path} still imports commera.api.permission")


class TestCanonicalEventCatalogSeam(IntegrationTestCase):
	def test_sdk_events_is_single_source_of_truth_for_webhooks_and_hooks(self):
		from commera import hooks
		from commera.events import webhooks
		from commera.sdk import events

		self.assertTrue(hasattr(events, "WEBHOOK_EVENTS"))
		self.assertTrue(hasattr(events, "NOTIFICATION_EVENTS"))
		self.assertTrue(callable(getattr(events, "build_commera_events_hook", None)))

		all_events = set(events.HANDLER_HOOKS["commera_events"])
		self.assertLessEqual(set(events.WEBHOOK_EVENTS), all_events)
		self.assertLessEqual(set(events.NOTIFICATION_EVENTS), set(events.WEBHOOK_EVENTS))

		self.assertEqual(webhooks.EVENTS, events.WEBHOOK_EVENTS)
		self.assertIs(webhooks.EVENTS, events.WEBHOOK_EVENTS)
		grouped_events = tuple(
			event for _group, items in webhooks.EVENT_GROUPS for event, _label, _description in items
		)
		self.assertEqual(grouped_events, events.WEBHOOK_EVENTS)
		self.assertEqual(events.build_commera_events_hook(), hooks.commera_events)
