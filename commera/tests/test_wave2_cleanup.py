import ast
import re
from pathlib import Path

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


class TestHooksAndPaymentDocEvent(IntegrationTestCase):
	def test_hooks_commera_events_builds_from_sdk_events(self):
		from commera import hooks
		from commera.sdk import events

		self.assertEqual(hooks.commera_events, events.build_commera_events_hook())
		self.assertIn(
			"commera.sdk.events.build_commera_events_hook", _imported_commera_modules("commera/hooks.py")
		)

	def test_hooks_app_permission_points_to_roles(self):
		from commera import hooks

		self.assertEqual(hooks.add_to_apps_screen[0]["has_permission"], "commera.roles.has_app_permission")

	def test_hooks_payment_request_event_lives_in_doc_events(self):
		from commera import hooks
		from commera.doc_events import payment_request

		self.assertEqual(
			hooks.doc_events["Gateway Payment Request"]["on_update"],
			"commera.doc_events.payment_request.on_payment_request_update",
		)
		self.assertTrue(callable(payment_request.on_payment_request_update))
		self.assertFalse((REPO_ROOT / "commera/api/payment_hooks.py").exists())
		imports = _imported_commera_modules("commera/doc_events/payment_request.py")
		self.assertIn("commera.cart_charges.get_charge_amount", imports)
		self.assertNotIn("commera.api.payments.get_charge_amount", imports)

	def test_hooks_selling_currencies_cache_points_to_store_config(self):
		from commera import hooks

		target = "commera.store_config.clear_selling_currencies_cache"
		legacy = "commera.utils.clear_selling_currencies_cache"

		settings_on_update = hooks.doc_events["Commera Settings"]["on_update"]
		price_list_on_update = hooks.doc_events["Price List"]["on_update"]
		price_list_on_trash = hooks.doc_events["Price List"]["on_trash"]

		for handlers in (settings_on_update, price_list_on_update, price_list_on_trash):
			self.assertIn(target, handlers)
			self.assertNotIn(legacy, handlers)


class TestUpwardImportsAndWave1Leftovers(IntegrationTestCase):
	def test_domain_modules_have_zero_api_or_www_imports(self):
		targets = (
			"commera/merchant_feed.py",
			"commera/commera_ecommerce/doctype/product_review/product_review.py",
			"commera/seo.py",
			"commera/commera_ecommerce/doctype/commera_settings/footer/footer_preview.py",
			"commera/reviews.py",
			"commera/shop_pages.py",
		)
		for rel_path in targets:
			self.assertTrue((REPO_ROOT / rel_path).is_file(), f"Missing expected module {rel_path}")
			imports = _imported_commera_modules(rel_path)
			upward = {
				mod
				for mod in imports
				if mod == "commera.api"
				or mod.startswith("commera.api.")
				or mod == "commera.www"
				or mod.startswith("commera.www.")
			}
			self.assertEqual(upward, set(), f"{rel_path} still imports upward modules: {upward}")

	def test_reviews_and_shop_pages_seams_expose_public_helpers(self):
		from commera import reviews, shop_pages

		self.assertEqual(reviews.PAGE_LENGTH, 10)
		self.assertEqual(
			reviews.get_rating_summary("__nonexistent_variant__"),
			{"review_count": 0, "average_rating": 0.0},
		)
		self.assertEqual(
			reviews.get_rating_histogram("__nonexistent_variant__"),
			{1: 0, 2: 0, 3: 0, 4: 0, 5: 0},
		)
		self.assertTrue(callable(reviews.get_reviews))

		self.assertEqual(shop_pages.PAGE_DOCTYPE, "Shop Web Page")
		self.assertEqual(shop_pages.get_page_url_prefix(), "/page/")
		self.assertEqual(shop_pages.get_page_url("about"), "/page/about")
		self.assertIsNone(shop_pages.get_page_url(None))

	def test_wave1_leftover_callers_import_canonical_modules(self):
		analytics_imports = _imported_commera_modules("commera/api/admin/analytics.py")
		for symbol in ("get_default_rates", "get_item_templates_by_item_code", "get_selling_price_lists"):
			self.assertIn(f"commera.catalog.pricing.{symbol}", analytics_imports)
		self.assertNotIn("commera.api.admin.catalog", analytics_imports)
		self.assertNotIn("commera.api.variant_pricing", analytics_imports)

		discounts_imports = _imported_commera_modules("commera/api/admin/discounts.py")
		for symbol in ("add_cod_charge", "get_charge_amount", "get_cod_charge", "set_delivery_charge_row"):
			self.assertIn(f"commera.cart_charges.{symbol}", discounts_imports)
		self.assertNotIn("commera.api.shipping", discounts_imports)

		wholesale_imports = _imported_commera_modules("commera/api/storefront/wholesale.py")
		for symbol in ("checkout_write_lock", "save_cart_quotation"):
			self.assertIn(f"commera.checkout_state.{symbol}", wholesale_imports)
		self.assertNotIn("commera.api.payments", wholesale_imports)

		permalink_imports = _imported_commera_modules("commera/www/cart/permalink.py")
		self.assertIn("commera.cart_stock.get_cart_price", permalink_imports)
		self.assertNotIn("commera.api.cart", permalink_imports)


class TestUtilsDelegationAndGetCartQuotationRename(IntegrationTestCase):
	def test_utils_delegates_store_config_leaf_symbols(self):
		from commera import store_config, utils

		for symbol in (
			"IN_CLAUSE_CHUNK_SIZE",
			"CURRENCY_SIGNS",
			"CURRENCY_TEXT_SYMBOLS",
			"get_store_company",
			"get_store_currency",
			"get_selling_currencies",
			"clear_selling_currencies_cache",
		):
			self.assertIs(
				getattr(utils, symbol), getattr(store_config, symbol), f"utils.{symbol} is duplicated"
			)

		tree = ast.parse((REPO_ROOT / "commera/utils.py").read_text(encoding="utf-8"))
		defined = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
		for fn in (
			"get_store_company",
			"get_store_currency",
			"get_selling_currencies",
			"clear_selling_currencies_cache",
		):
			self.assertNotIn(fn, defined, f"utils.py should delegate {fn} instead of redefining it")

	def test_core_drops_private_get_cart_quotation_alias_and_callers_use_public_name(self):
		from commera import core

		self.assertTrue(callable(core.get_cart_quotation))
		self.assertFalse(hasattr(core, "_get_cart_quotation"))

		stale_files = []
		pattern = re.compile(r"\b_get_cart_quotation\b")
		for path in sorted((REPO_ROOT / "commera").rglob("*.py")):
			rel = path.relative_to(REPO_ROOT).as_posix()
			if rel == "commera/tests/test_wave2_cleanup.py":
				continue
			if pattern.search(path.read_text(encoding="utf-8")):
				stale_files.append(rel)
		self.assertEqual(stale_files, [], f"Stale _get_cart_quotation references remain: {stale_files}")
