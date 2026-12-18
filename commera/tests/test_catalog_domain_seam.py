# Copyright (c) 2026, company@bwhstudios.com and Contributors

import ast
import importlib
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

from commera.tests.test_product_onboarding import ProductOnboardingTestCase

APP_ROOT = Path(__file__).resolve().parents[2]
CATALOG_API_PATH = APP_ROOT / "commera" / "api" / "admin" / "catalog.py"
CATALOG_DOMAIN_MODULES = {
	"commera.catalog.media": ("parse_image_urls", "validate_image_urls"),
	"commera.catalog.pricing": ("apply_variant_prices",),
	"commera.catalog.listing": (
		"ProductSummaries",
		"get_product_chain",
		"read_product_list",
		"read_top_products",
		"read_pricing_rows",
	),
	"commera.catalog.detail": (
		"build_product_detail",
		"sort_by_first_item",
		"get_recent_product_sales",
	),
	"commera.catalog.collections": (
		"save_category",
		"save_collection",
		"save_product_collections",
		"save_variant_collections",
		"get_collection",
		"parse_collections",
		"parse_item_templates",
		"get_collection_templates",
		"product_names",
		"get_template_collections",
		"get_collection_titles",
		"get_store_collections_query",
		"get_collection_product_counts",
		"get_collection_title",
		"get_writable_configurators",
		"add_to_category_collection",
	),
	"commera.catalog.attributes": (
		"get_picker_values",
		"decorate_value_with_swatch",
		"is_placeholder_value",
		"is_option_attribute",
		"get_swatches_for_attributes",
		"get_attribute_usage_counts",
		"get_value_usage",
		"check_abbreviations_are_distinct",
	),
	"commera.catalog.options": (
		"parse_options",
		"get_option_axes",
		"get_hidden_axis",
		"get_wanted_combinations",
		"resolve_option_sizes",
		"add_missing_attribute_values",
		"get_option_configurator",
		"get_wanted_options",
		"get_wanted_pairs",
		"set_product_variants",
		"add_variant_items",
		"get_variant_values",
		"get_current_options",
		"add_template_attributes",
		"get_template_attributes",
		"has_editable_options",
		"switch_option_attribute",
		"fit_variant_names",
		"parse_option_size_pairs",
		"get_variant_items_by_combination",
		"get_listed_item_codes_by_page",
		"get_listed_item_codes",
		"get_listed_combinations",
		"sort_by_size_order",
		"price_new_variants",
		"get_copyable_compare_at",
		"rename_product_options",
		"save_product_options_for_template",
	),
	"commera.catalog.products": (
		"HISTORY_BLOCKERS",
		"CLEARED_ON_ITEM_TRASH",
		"check_title_length",
		"check_option_names_fit",
		"save_product",
		"update_product_doc",
		"check_product_has_no_history",
		"check_product_chain_is_deletable",
		"delete_product_chain",
		"save_product_published",
	),
}


def get_module_path(dotted: str) -> Path:
	return APP_ROOT.joinpath(*dotted.split(".")).with_suffix(".py")


class TestCatalogDomainStructure(IntegrationTestCase):
	def test_domain_modules_expose_clean_public_apis_without_whitelist_or_upward_imports(self):
		for dotted, symbols in CATALOG_DOMAIN_MODULES.items():
			path = get_module_path(dotted)
			self.assertTrue(path.is_file(), f"Missing domain module: {path}")

			tree = ast.parse(path.read_text(), filename=str(path))
			for node in ast.walk(tree):
				if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
					decs = [ast.unparse(dec) for dec in node.decorator_list]
					self.assertFalse(
						any("whitelist" in dec for dec in decs),
						f"{dotted}.{node.name} must not carry @frappe.whitelist",
					)
				if isinstance(node, ast.ImportFrom) and node.module:
					self.assertFalse(
						node.module == "commera.api"
						or node.module.startswith(("commera.api.", "commera.www.")),
						f"{dotted} has upward import from {node.module}",
					)
				if isinstance(node, ast.Import):
					for alias in node.names:
						self.assertFalse(
							alias.name == "commera.api"
							or alias.name.startswith(("commera.api.", "commera.www.")),
							f"{dotted} has upward import of {alias.name}",
						)

			module = importlib.import_module(dotted)
			for symbol in symbols:
				self.assertTrue(hasattr(module, symbol), f"{dotted} missing public symbol {symbol}")

	def test_admin_catalog_api_is_thin_and_has_no_unused_imports(self):
		source = CATALOG_API_PATH.read_text()
		line_count = len(source.splitlines())
		self.assertLess(
			line_count, 700, f"commera/api/admin/catalog.py is {line_count} lines (expected < 700)"
		)

		tree = ast.parse(source, filename=str(CATALOG_API_PATH))
		imported = {}
		for node in tree.body:
			if isinstance(node, ast.ImportFrom):
				for alias in node.names:
					imported[alias.asname or alias.name] = node.lineno
			elif isinstance(node, ast.Import):
				for alias in node.names:
					imported[alias.asname or alias.name.split(".")[0]] = node.lineno

		used = {
			node.id
			for node in ast.walk(tree)
			if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
		}
		unused = sorted(name for name in imported if name not in used)
		self.assertEqual(unused, [], f"Unused imports in commera/api/admin/catalog.py: {unused}")


class TestCatalogDomainIntegration(ProductOnboardingTestCase):
	def test_end_to_end_product_lifecycle_through_catalog_domain_modules(self):
		from commera.catalog.attributes import (
			create_attribute_record,
			get_swatches_for_attributes,
			read_attribute_values,
			save_swatch,
		)
		from commera.catalog.collections import (
			get_template_collections,
			save_collection,
			save_product_collections,
		)
		from commera.catalog.detail import build_product_detail
		from commera.catalog.listing import get_product_chain, read_product_list
		from commera.catalog.products import delete_product_chain, save_product, update_product_doc

		attr_name = f"Seam Tone {self.suffix}"
		created_attr = create_attribute_record(attr_name, "Amber, Cobalt")
		self.assertEqual(created_attr["name"], attr_name)

		save_swatch(attr_name, "Amber", color="#D97706")
		swatches = get_swatches_for_attributes([attr_name])
		self.assertEqual(swatches[attr_name]["Amber"]["color"], "#D97706")
		values = read_attribute_values(attr_name)
		self.assertEqual({row["value"] for row in values}, {"Amber", "Cobalt"})

		collection = save_collection(f"Seam Collection {self.suffix}")
		title = f"Seam Linen Shirt {self.suffix}"
		created = save_product(
			title=title,
			category=self.item_group,
			options=[{"attribute": attr_name, "values": ["Amber", "Cobalt"]}],
			price=120,
			sale_price=95,
		)
		template = created["name"]

		save_product_collections(template, [collection["name"]])
		self.assertIn(collection["name"], get_template_collections([template])[template])

		detail = build_product_detail(template)
		self.assertEqual(detail["title"], title)
		self.assertEqual(len(detail["variants"]), 2)
		self.assertEqual(detail["variants"][0]["sizes"][0]["default_rate"], 120)
		self.assertEqual(detail["variants"][0]["sizes"][0]["sale_rate"], 95)

		listing = read_product_list(search=title)
		self.assertEqual(listing["total"], 1)
		self.assertEqual(listing["products"][0]["name"], template)
		self.assertEqual(listing["products"][0]["price_from"], 95)

		updated_title = f"Seam Linen Tunic {self.suffix}"
		update_product_doc(template, title=updated_title, description="Breathable weave")
		self.assertEqual(build_product_detail(template)["title"], updated_title)

		chain = get_product_chain(template)
		self.assertEqual(len(chain["variants"]), 2)
		self.assertEqual(len(chain["item_codes"]), 2)

		deleted = delete_product_chain(template)
		self.assertEqual(deleted, {"deleted": template})
		self.assertFalse(frappe.db.exists("Item", template))

	def test_save_product_with_price_requires_item_price_create_and_write_permissions(self):
		from unittest.mock import patch

		from frappe.permissions import add_permission, update_permission_property

		from commera.catalog.products import save_product

		self.addCleanup(frappe.set_user, "Administrator")
		role_name = f"Catalog Pricing Seam Role {self.suffix}"
		frappe.get_doc({"doctype": "Role", "role_name": role_name}).insert(ignore_permissions=True)
		for doctype, perms in (
			("Item", ("read", "write", "create")),
			("Style Attribute Configurator", ("read", "write", "create")),
			("Style Attribute Variant", ("read", "write", "create")),
			("Item Attribute", ("read", "write", "create")),
			("Item Group", ("read",)),
			("UOM", ("read",)),
			("Price List", ("read",)),
			("Item Price", ("read", "create")),
		):
			add_permission(doctype, role_name, 0)
			for ptype in perms:
				update_permission_property(doctype, role_name, 0, ptype, 1)

		email = f"catalog-seam-{self.suffix}@example.com"
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Catalog",
				"user_type": "System User",
				"send_welcome_email": 0,
				"roles": [{"role": role_name}],
			}
		).insert(ignore_permissions=True)
		frappe.set_user(user.name)

		unpriced = save_product(title=f"Unpriced Permitted Item {self.suffix}", category=self.item_group)
		self.assertTrue(frappe.db.exists("Item", unpriced["name"]))

		with self.assertRaises(frappe.PermissionError):
			save_product(title=f"Restricted Price Item {self.suffix}", category=self.item_group, price=150)

		frappe.set_user("Administrator")
		update_permission_property("Item Price", role_name, 0, "create", 0)
		frappe.set_user(user.name)
		with (
			patch("commera.catalog.pricing.BACKGROUND_INSERT_THRESHOLD", 0),
			self.assertRaises(frappe.PermissionError),
		):
			save_product(title=f"No Create Price Item {self.suffix}", category=self.item_group, price=150)
