# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

import frappe
from frappe.utils.nestedset import get_descendants_of
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera import seo, utils
from commera.api.admin.catalog import create_product
from commera.commera_ecommerce.doctype.commera_settings.navbar import navbar_manager
from commera.patches import add_collection_slugs
from commera.product_collections import (
	CATEGORY,
	STORE_COLLECTIONS,
	add_collection_products,
	add_store_collections_parent,
	get_category_for_item_group,
	get_item_collections,
)
from commera.sdk import catalog
from commera.storefront_cache import is_domain_dirty
from commera.tests.test_product_details import ProductDetailPriceTestCase
from commera.tests.test_product_onboarding import ProductOnboardingTestCase
from commera.themes.commera_standard.pages.products import details as standard_details
from commera.themes.commera_standard.pages.products import list as standard_list
from commera.www.products import details as www_details
from commera.www.products import list as www_list
from commera.www.sitemap_segment import SEGMENT_CONFIG, get_segment_filters


class TestCollectionStorefront(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		add_store_collections_parent()
		frappe.local.commera_storefront_menu = None
		self.addCleanup(setattr, frappe.local, "commera_storefront_menu", None)
		self.addCleanup(setattr, frappe.local, "form_dict", frappe._dict())

	def use_request(self, path, query_string):
		frappe.local.request = Request(EnvironBuilder(path=path, query_string=query_string).get_environ())
		self.addCleanup(setattr, frappe.local, "request", None)

	def make_group(self, label, parent=STORE_COLLECTIONS, is_group=0):
		group = frappe.new_doc("Item Group")
		group.item_group_name = f"{label} {self.suffix}"
		group.custom_displayname = label
		group.parent_item_group = parent
		group.is_group = is_group
		group.insert()
		return group.name

	def make_product(self, item_groups):
		item_template = create_product(
			title=f"Shop Product {frappe.generate_hash(length=6)}",
			category=item_groups[0],
			collections=[get_category_for_item_group(item_group) for item_group in item_groups],
		)["name"]
		configurator = frappe.db.get_value("Style Attribute Configurator", {"item_template": item_template})
		frappe.db.set_value("Style Attribute Variant", {"configurator": configurator}, "is_published", 1)
		return frappe._dict(
			item_template=item_template,
			configurator=configurator,
			routes=frappe.get_all(
				"Style Attribute Variant", filters={"configurator": configurator}, pluck="route"
			),
		)

	def get_slug(self, item_group):
		return frappe.db.get_value(CATEGORY, get_category_for_item_group(item_group), "route_slug")

	def www_routes(self, **filters):
		filters = {"category": "", "subcategory": [], **filters}
		www_list.apply_category_scope(filters)
		return {card["route"] for card in utils.get_product_list(filters, page_length=100)}

	def test_a_hidden_collection_lists_its_products_and_its_sub_collections(self):
		outerwear = self.make_group("Outerwear", is_group=1)
		coats = self.make_product([self.make_group("Coats", parent=outerwear)])
		jackets = self.make_product([self.make_group("Jackets", parent=outerwear)])
		self.make_product([self.make_group("Socks")])
		slug = self.get_slug(outerwear)
		expected = {*coats.routes, *jackets.routes}

		self.assertEqual(self.www_routes(category=slug), expected)
		self.assertEqual(
			{card["handle"] for card in catalog.list_products(collection=slug, page_size=48)["products"]},
			expected,
		)

		self.use_request("/products", f"category={slug}")
		frappe.local.form_dict = frappe._dict(category=slug)
		context = standard_list.get_context(frappe._dict())
		self.assertEqual(context.collection["handle"], slug)
		self.assertEqual({card["handle"] for card in context.listing["products"]}, expected)
		self.assertTrue(context.seo["url"].endswith(f"/products?category={slug}"))

	def test_a_menu_tab_lists_what_its_item_group_links_listed(self):
		shirts = self.make_group("Shirts")
		denim = self.make_group("Denim")
		shirt, jeans = self.make_product([shirts]), self.make_product([denim])
		self.make_product([self.make_group("Hats")])
		tab = navbar_manager.create_node("", f"Tab {self.suffix}", "", []).name
		navbar_manager.create_node(tab, f"Shirts {self.suffix}", "Item Group", [shirts])
		navbar_manager.create_node(tab, f"Denim {self.suffix}", "Item Group", [denim])
		frappe.local.commera_storefront_menu = None

		tab_slug = frappe.db.get_value(CATEGORY, tab, "route_slug")
		self.assertEqual(self.www_routes(category=tab_slug), {*shirt.routes, *jeans.routes})
		self.assertEqual(self.www_routes(category=tab_slug, subcategory=[shirts]), set(shirt.routes))

	def test_a_subcategory_item_group_and_its_handle_list_the_same(self):
		shirts = self.make_group("Shirts")
		shirt = self.make_product([shirts])
		self.make_product([self.make_group("Belts")])

		by_group = self.www_routes(subcategory=[shirts])
		self.assertEqual(by_group, set(shirt.routes))
		self.assertEqual(self.www_routes(subcategory=[self.get_slug(shirts)]), by_group)
		self.assertEqual(self.www_routes(subcategory=[f"no-such-{self.suffix}"]), set())

	def test_an_unknown_category_is_never_echoed(self):
		filters = {"category": "<script>x</script>", "subcategory": []}

		self.assertIsNone(www_list.apply_category_scope(filters))
		self.assertEqual(filters["category"], "")
		self.assertNotIn("category_collections", filters)

	def test_a_colliding_slug_gets_a_suffix_and_a_typed_duplicate_throws(self):
		first = frappe.get_doc(
			{"doctype": CATEGORY, "category_name": f"Linen {self.suffix}", "show_in_menu": 0}
		).insert()
		second = frappe.get_doc(
			{
				"doctype": CATEGORY,
				"category_name": f"linen {self.suffix}",
				"parent_ecommerce_category": first.name,
				"show_in_menu": 0,
			}
		).insert()

		self.assertEqual(first.route_slug, frappe.scrub(f"Linen {self.suffix}"))
		self.assertEqual(second.route_slug, f"{first.route_slug}_2")
		typed = frappe.get_doc(
			{
				"doctype": CATEGORY,
				"category_name": f"Wool {self.suffix}",
				"route_slug": first.route_slug,
				"show_in_menu": 0,
			}
		)
		self.assertRaises(frappe.ValidationError, typed.insert)

	def test_a_slug_survives_an_item_group_rename(self):
		group = self.make_group("Silk")
		slug = self.get_slug(group)

		frappe.rename_doc("Item Group", group, f"Satin {self.suffix}")

		self.assertEqual(
			frappe.db.get_value(CATEGORY, {"item_group": f"Satin {self.suffix}"}, "route_slug"), slug
		)

	def test_the_patch_fills_missing_slugs_and_runs_twice_safely(self):
		group = self.make_group("Velvet")
		category = get_category_for_item_group(group)
		slug = frappe.db.get_value(CATEGORY, category, "route_slug")
		frappe.db.set_value(CATEGORY, category, "route_slug", "")

		add_collection_slugs.execute()
		add_collection_slugs.execute()

		self.assertEqual(frappe.db.get_value(CATEGORY, category, "route_slug"), slug)

	def test_a_plain_menu_link_entry_gets_no_slug(self):
		tab = navbar_manager.create_node("", f"Tab {self.suffix}", "", []).name
		entry = navbar_manager.create_node(
			tab, f"Link {self.suffix}", "Item Group", [self.make_group("Ties")]
		)

		self.assertTrue(frappe.db.get_value(CATEGORY, tab, "route_slug"))
		self.assertFalse(frappe.db.get_value(CATEGORY, entry.name, "route_slug"))

	def test_hidden_collections_reach_the_sitemap_and_llms_but_not_the_menu_rows(self):
		group = self.make_group("Scarves")
		category = get_category_for_item_group(group)
		slug = frappe.db.get_value(CATEGORY, category, "route_slug")

		config = SEGMENT_CONFIG["collections"]
		self.assertIn(
			category, frappe.get_all(config["doctype"], filters=get_segment_filters(config), pluck="name")
		)
		self.assertIn(
			slug, [collection["handle"] for collection in catalog.list_collections(menu_only=False)]
		)
		self.assertNotIn(slug, [collection["handle"] for collection in catalog.list_collections()])

	def test_the_collection_canonical_keeps_its_handle(self):
		self.use_request("/products", "category=x&page=2")

		result = seo.build_collection_seo("Coats", [], handle="coats")

		self.assertTrue(result["url"].endswith("/products?category=coats"))

	def test_adding_a_product_to_a_collection_bumps_the_catalog(self):
		category = get_category_for_item_group(self.make_group("Gloves"))
		product = self.make_product([self.make_group("Mittens")])
		frappe.local._commera_sf_dirty_domains = set()

		add_collection_products({category: [product.configurator]})

		self.assertTrue(is_domain_dirty(("catalog",)))

	def test_item_group_discounts_match_the_same_lines_as_before(self):
		accessories = self.make_group("Accessories", is_group=1)
		bags = self.make_group("Bags", parent=accessories)
		sale = self.make_group("Sale")
		products = [self.make_product([bags]), self.make_product([sale, bags]), self.make_product([sale])]
		discount = frappe.new_doc("Commera Discount")

		matches = []
		for product in products:
			item = frappe._dict(
				item_code=product.item_template,
				item_group=frappe.db.get_value("Item", product.item_template, "item_group"),
			)
			for target in (accessories, bags, sale):
				before = not {target, *get_descendants_of("Item Group", target)}.isdisjoint(
					{item.item_group, *get_item_collections(item.item_code)}
				)
				with self.subTest(product=product.item_template, target=target):
					self.assertEqual(discount.is_in_item_group(item, target), before)
				matches.append(before)
		self.assertIn(True, matches)
		self.assertIn(False, matches)


class TestCollectionProductPage(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.route = self.make_priced_variant("CRUMB", default_rate=40)
		self.first = frappe.db.get_value(
			CATEGORY, {"item_group": self.item_group}, ["name", "route_slug"], as_dict=True
		)
		self.edit = frappe.get_doc(
			{"doctype": CATEGORY, "category_name": f"Edit {self.suffix}", "show_in_menu": 0}
		).insert()
		add_collection_products({self.edit.name: [self.configurator]})
		self.addCleanup(setattr, frappe.local, "form_dict", frappe._dict())

	def render_standard(self, **form):
		frappe.local.form_dict = frappe._dict(route=self.route, **form)
		return standard_details.get_context(frappe._dict())

	def render_www(self, **form):
		frappe.local.form_dict = frappe._dict(route=self.route, **form)
		context = frappe._dict()
		www_details.get_context(context)
		return context

	def crumb_json_ld(self, context):
		return next(entry for entry in context.json_ld if entry.get("@type") == "BreadcrumbList")

	def test_the_crumb_names_the_first_collection(self):
		context = self.render_standard()

		self.assertEqual(context.breadcrumb_links[1]["url"], f"/products?category={self.first.route_slug}")
		self.assertEqual(
			self.render_www().breadcrumbs[1]["href"], f"/products?category={self.first.route_slug}"
		)

	def test_from_a_collection_holding_the_product_names_that_collection(self):
		for context, crumb in (
			(self.render_standard(**{"from": self.edit.route_slug}), "url"),
			(self.render_www(**{"from": self.edit.route_slug}), "href"),
		):
			crumbs = context.breadcrumb_links if crumb == "url" else context.breadcrumbs
			self.assertEqual(crumbs[1][crumb], f"/products?category={self.edit.route_slug}")
			self.assertFalse(context.get("skip_ssr_cache"))
			self.assertIn(self.first.route_slug, str(self.crumb_json_ld(context)))
			self.assertNotIn(self.edit.route_slug, str(self.crumb_json_ld(context)))
			self.assertNotIn("from=", context.seo["url"])

	def test_from_an_unknown_or_foreign_collection_falls_back_and_skips_the_cache(self):
		foreign = frappe.get_doc(
			{"doctype": CATEGORY, "category_name": f"Foreign {self.suffix}", "show_in_menu": 0}
		).insert()
		for handle in (foreign.route_slug, f"no-such-{self.suffix}"):
			with self.subTest(handle=handle):
				context = self.render_standard(**{"from": handle})
				self.assertEqual(
					context.breadcrumb_links[1]["url"], f"/products?category={self.first.route_slug}"
				)
				self.assertTrue(context.skip_ssr_cache)
