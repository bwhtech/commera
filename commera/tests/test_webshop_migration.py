from unittest.mock import patch

import frappe
from frappe.utils import now
from frappe.website.path_resolver import resolve_redirect

from commera.api.admin.onboarding import get_existing_store
from commera.catalog.option_rules import SIZE_ATTRIBUTE, ensure_attribute_exists
from commera.catalog.options import add_missing_attribute_values
from commera.catalog.swatches import COLOUR_ATTRIBUTE
from commera.importers import erpnext_items as erpnext_import
from commera.importers import webshop as webshop_migration
from commera.setup.onboarding import adopt_existing_company
from commera.tests import test_erpnext_import
from commera.tests.test_product_onboarding import ProductOnboardingTestCase


def common_columns() -> str:
	ts_type = "timestamp(6)" if frappe.db.db_type == "postgres" else "datetime(6)"
	return f"name varchar(140) primary key, creation {ts_type}, modified {ts_type}"


CHILD_COLUMNS = "parent varchar(140), parenttype varchar(140)"
WEBSHOP_TABLES = {
	"Website Item": "item_code varchar(140), variant_of varchar(140), web_item_name varchar(140), route text, slideshow varchar(140), "
	"website_image text, web_long_description text, website_warehouse varchar(140), published int",
	"Item Review": "item varchar(140), `user` varchar(140), rating decimal(3,2), review_title varchar(140), "
	"comment text",
	"Wishlist": "`user` varchar(140)",
	"Wishlist Item": f"{CHILD_COLUMNS}, item_code varchar(140)",
	"Website Offer": f"{CHILD_COLUMNS}, offer_title varchar(140)",
}
SHOPPER = "Administrator"
LONG_DESCRIPTION = "<p>Hand-stitched from organic cotton.</p>"


class TestWebshopMigration(ProductOnboardingTestCase):
	make_template = test_erpnext_import.TestErpnextImport.make_template
	run_import = test_erpnext_import.TestErpnextImport.run_import

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.created_tables = [
			doctype for doctype in WEBSHOP_TABLES if not frappe.db.table_exists(doctype, cached=False)
		]
		for doctype in cls.created_tables:
			frappe.db.sql_ddl(f"create table `tab{doctype}` ({common_columns()}, {WEBSHOP_TABLES[doctype]})")
		cls.added_category_columns = not frappe.db.has_column("Item Group", "route")
		if cls.added_category_columns:
			frappe.db.sql_ddl(
				"alter table `tabItem Group` add column route varchar(140), add column show_in_website int"
			)
		if frappe.db.db_type == "postgres":
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
		cls.clear_schema_cache()

	@classmethod
	def clear_schema_cache(cls):
		frappe.client_cache.delete_keys("db_tables*")
		frappe.client_cache.delete_keys("table_columns::tabItem Group")

	@classmethod
	def tearDownClass(cls):
		frappe.db.rollback()
		if cls.added_category_columns:
			frappe.db.sql_ddl("alter table `tabItem Group` drop column route, drop column show_in_website")
		for doctype in cls.created_tables:
			frappe.db.sql_ddl(f"drop table `tab{doctype}`")
		if frappe.db.db_type == "postgres":
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
		cls.clear_schema_cache()
		super().tearDownClass()

	def setUp(self):
		super().setUp()
		ensure_attribute_exists(COLOUR_ATTRIBUTE, "Red", "RED")
		ensure_attribute_exists(SIZE_ATTRIBUTE, "S", "S")
		add_missing_attribute_values(COLOUR_ATTRIBUTE, ["Red", "Blue"])
		add_missing_attribute_values(SIZE_ATTRIBUTE, ["S", "M"])
		self.item_code = self.make_plain_item()

	def add_row(self, doctype, **values):
		values = {"name": frappe.generate_hash(length=10), "creation": now(), "modified": now(), **values}
		frappe.qb.into(frappe.qb.DocType(doctype)).columns(*values).insert(*values.values()).run()
		return values["name"]

	def add_website_item(self, item_code, route, **values):
		return self.add_row("Website Item", item_code=item_code, route=route, **{"published": 1, **values})

	def make_slideshow(self, *images):
		slideshow = frappe.new_doc("Website Slideshow")
		slideshow.slideshow_name = f"Webshop Slideshow {frappe.generate_hash(length=6)}"
		for image in images:
			slideshow.append("slideshow_items", {"image": image})
		slideshow.insert(ignore_permissions=True)
		return slideshow.name

	def get_product(self, item_code, option=None):
		filters = {"item_style": item_code, **({"attribute_value": option} if option else {})}
		return frappe.get_doc("Style Attribute Variant", filters)

	def get_images(self, item_code, option=None):
		return [row.image for row in self.get_product(item_code, option).images]

	def get_redirect(self, path):
		with self.assertRaises(frappe.Redirect):
			resolve_redirect(path)
		return frappe.flags.redirect_location

	def get_preselected(self, item_code):
		(item,) = erpnext_import.get_preview(item_code, 0, 50)["items"]
		return item["preselected"]

	def test_only_published_website_items_are_preselected(self):
		hidden, never_listed = self.make_plain_item(), self.make_plain_item()
		self.add_website_item(self.item_code, "products/shown")
		self.add_website_item(hidden, "products/hidden", published=0)

		self.assertEqual(erpnext_import.get_preview(self.item_code, 0, 50)["webshop_total"], 1)
		self.assertTrue(self.get_preselected(self.item_code))
		self.assertFalse(self.get_preselected(hidden))
		self.assertFalse(self.get_preselected(never_listed))

	def test_every_item_is_listed_under_webshop_or_erpnext_but_never_both(self):
		hidden, never_listed = self.make_plain_item(), self.make_plain_item()
		self.add_website_item(self.item_code, "products/shown")
		self.add_website_item(hidden, "products/hidden", published=0)

		def get_listed(catalog):
			return {
				item["item_code"]
				for item in erpnext_import.get_preview("ONB-PLAIN-", 0, 500, catalog)["items"]
			}

		ours = {self.item_code, hidden, never_listed}
		self.assertEqual(get_listed("webshop") & ours, {self.item_code})
		self.assertEqual(get_listed("erpnext") & ours, {hidden, never_listed})

	def test_a_site_without_webshop_preselects_every_item_and_imports_nothing_extra(self):
		with patch.object(webshop_migration, "has_webshop_data", return_value=False):
			preview = erpnext_import.get_preview(self.item_code, 0, 50)
			_log, status = self.run_import([self.item_code])

		self.assertEqual(preview["webshop_total"], 0)
		self.assertTrue(preview["items"][0]["preselected"])
		self.assertEqual((status["created"], status["webshop"]), (1, {}))

	def test_photos_route_and_description_come_from_the_website_item(self):
		self.add_website_item(
			self.item_code,
			f"products/mug-{self.suffix}",
			slideshow=self.make_slideshow("/files/front.jpg", "/files/back.jpg"),
			website_image="/files/single.jpg",
			web_long_description=LONG_DESCRIPTION,
		)
		self.run_import([self.item_code])

		self.assertEqual(self.get_images(self.item_code), ["/files/front.jpg", "/files/back.jpg"])
		self.assertEqual(self.get_product(self.item_code).route, f"mug-{self.suffix}")
		self.assertEqual(frappe.db.get_value("Item", self.item_code, "description"), LONG_DESCRIPTION)

	def test_a_description_written_in_erpnext_is_kept(self):
		frappe.db.set_value("Item", self.item_code, "description", "Written by the merchant")
		self.add_website_item(self.item_code, "products/kept", web_long_description=LONG_DESCRIPTION)
		self.run_import([self.item_code])

		self.assertEqual(
			frappe.db.get_value("Item", self.item_code, "description"), "Written by the merchant"
		)

	def test_each_colour_keeps_its_own_photos_and_the_template_fills_the_rest(self):
		template, (red, _blue) = self.make_template(
			[COLOUR_ATTRIBUTE, SIZE_ATTRIBUTE],
			[{COLOUR_ATTRIBUTE: "Red", SIZE_ATTRIBUTE: "S"}, {COLOUR_ATTRIBUTE: "Blue", SIZE_ATTRIBUTE: "S"}],
		)
		self.add_website_item(template, f"shirt-{self.suffix}", website_image="/files/shirt.jpg")
		self.add_website_item(
			red, f"shirt-red-{self.suffix}", variant_of=template, website_image="/files/red.jpg"
		)
		self.run_import([template])

		self.assertEqual(self.get_images(template, "Red"), ["/files/red.jpg"])
		self.assertEqual(self.get_images(template, "Blue"), ["/files/shirt.jpg"])

	def test_every_old_url_redirects_to_its_product_and_nothing_else_does(self):
		template, variants = self.make_template(
			[COLOUR_ATTRIBUTE, SIZE_ATTRIBUTE],
			[{COLOUR_ATTRIBUTE: "Red", SIZE_ATTRIBUTE: "S"}, {COLOUR_ATTRIBUTE: "Red", SIZE_ATTRIBUTE: "M"}],
		)
		folder = f"apparel-{self.suffix}"
		self.add_website_item(template, f"{folder}/shirt")
		for variant in variants:
			self.add_website_item(variant, f"{folder}/{variant}", variant_of=template)
		self.run_import([template])

		product_url = f"/products/{folder}/shirt"
		self.assertEqual(f"/products/{self.get_product(template).route}", product_url)
		for old_path in (f"{folder}/shirt", *(f"{folder}/{variant}" for variant in variants)):
			self.assertEqual(self.get_redirect(old_path), product_url)
		resolve_redirect(f"{folder}/about-us")

	def test_two_items_whose_urls_differ_only_by_products_both_keep_working(self):
		other = self.make_plain_item()
		self.add_website_item(self.item_code, f"lamp-{self.suffix}")
		self.add_website_item(other, f"products/lamp-{self.suffix}")
		self.run_import([self.item_code, other])

		routes = {self.get_product(self.item_code).route, self.get_product(other).route}
		self.assertEqual(len(routes), 2)
		self.assertIn(f"lamp-{self.suffix}", routes)

	def test_the_webshop_name_and_extra_categories_come_across(self):
		group = frappe.new_doc("Item Group", item_group_name=f"Gifts {self.suffix}")
		group.parent_item_group = "All Item Groups"
		group.insert(ignore_permissions=True)
		website_item = self.add_website_item(
			self.item_code,
			f"gift-{self.suffix}",
			web_item_name="The Gift Mug",
			website_image="/files/gift.jpg",
		)
		self.add_row(
			"Website Item Group", parent=website_item, parenttype="Website Item", item_group=group.name
		)
		(item,) = erpnext_import.get_preview(self.item_code, 0, 50)["items"]
		self.assertEqual(item["image"], "/files/gift.jpg")
		self.run_import([self.item_code])

		product = self.get_product(self.item_code)
		self.assertEqual(product.display_name, "The Gift Mug")
		collections = frappe.get_all(
			"Commera Collection",
			{"title": ["in", [group.name, frappe.db.get_value("Item", self.item_code, "item_group")]]},
			pluck="name",
		)
		self.assertEqual(len(collections), 2)
		for collection in collections:
			products = [row.product for row in frappe.get_doc("Commera Collection", collection).products]
			self.assertIn(product.configurator, products)

	def set_category_route(self, item_group, route, show_in_website=1):
		table = frappe.qb.DocType("Item Group")
		(
			frappe.qb.update(table)
			.set(table.route, route)
			.set(table.show_in_website, show_in_website)
			.where(table.name == item_group)
			.run()
		)

	def test_old_category_pages_redirect_to_their_collection(self):
		item_group = frappe.db.get_value("Item", self.item_code, "item_group")
		self.set_category_route(item_group, f"home-{self.suffix}/mugs")
		self.run_import([self.item_code])

		slug = frappe.db.get_value("Commera Collection", {"title": item_group}, "route_slug")
		self.assertEqual(self.get_redirect(f"home-{self.suffix}/mugs"), f"/products?category={slug}")
		self.assertEqual(self.get_redirect("all-products"), "/products")

	def test_a_category_at_a_commera_page_or_hidden_from_the_shop_gets_no_redirect(self):
		item_group = frappe.db.get_value("Item", self.item_code, "item_group")
		self.set_category_route(item_group, "products")
		self.run_import([self.item_code])
		resolve_redirect("products")

		self.set_category_route(item_group, f"hidden-{self.suffix}", show_in_website=0)
		webshop_migration.add_category_redirects()
		resolve_redirect(f"hidden-{self.suffix}")

	def test_reserved_and_storefront_website_item_routes_do_not_create_redirects(self):
		reserved_routes = (
			"account",
			"cart",
			"login",
			"api/method/ping",
			"account/orders",
			"cart/checkout",
			"products/other-product",
		)
		items = []
		for route in reserved_routes:
			code = self.make_plain_item()
			self.add_website_item(code, route)
			items.append(code)
		self.run_import(items)

		for route in reserved_routes:
			with self.subTest(route=route):
				resolve_redirect(route)

	def test_nested_reserved_and_storefront_category_routes_do_not_create_redirects(self):
		item_group = frappe.db.get_value("Item", self.item_code, "item_group")
		self.run_import([self.item_code])
		for route in ("account/orders", "cart/checkout", "api/method/ping", "products/sale"):
			with self.subTest(route=route):
				self.set_category_route(item_group, route)
				webshop_migration.add_category_redirects()
				resolve_redirect(route)

	def test_invalid_website_item_route_does_not_overwrite_product_route(self):
		for bad_route in ("../escape", "products/bad?query=1", "products/bad space"):
			with self.subTest(bad_route=bad_route):
				code = self.make_plain_item()
				self.add_website_item(code, bad_route)
				self.run_import([code])
				self.assertNotEqual(self.get_product(code).route, bad_route.removeprefix("products/"))

	def test_reviews_and_wishlists_move_and_offers_are_counted(self):
		website_item = self.add_website_item(self.item_code, "products/loved")
		review = {"item": self.item_code, "user": SHOPPER}
		self.add_row("Item Review", **review, rating=0.2, review_title="Old", creation="2024-01-01")
		self.add_row("Item Review", **review, rating=0.8, review_title="Newest", creation="2025-01-01")
		self.add_row("Item Review", item=self.item_code, user="Guest", rating=1, review_title="Nobody")
		self.add_row("Item Review", item=self.make_plain_item(), user=SHOPPER, rating=1)
		self.add_row("Wishlist Item", parent=SHOPPER, parenttype="Wishlist", item_code=self.item_code)
		self.add_row("Website Offer", parent=website_item, parenttype="Website Item", offer_title="Gift")

		_log, status = self.run_import([self.item_code])

		self.assertEqual(status["webshop"], {"reviews": 1, "wishlist_items": 1, "dropped_offers": 1})
		product = self.get_product(self.item_code)
		self.assertEqual((product.review_count, product.average_rating), (1, 4))
		self.assertEqual(
			frappe.get_all("Product Review", {"variant": product.name}, ["owner", "review_title"]),
			[{"owner": SHOPPER, "review_title": "Newest"}],
		)
		self.assertTrue(frappe.db.exists("Commera Wishlist Item", {"user": SHOPPER, "product": product.name}))

	def test_reviews_stay_behind_when_the_merchant_leaves_them_out(self):
		self.add_website_item(self.item_code, "products/unloved")
		self.add_row("Item Review", item=self.item_code, user=SHOPPER, rating=1)
		self.add_row("Wishlist Item", parent=SHOPPER, parenttype="Wishlist", item_code=self.item_code)

		_log, status = self.run_import([self.item_code], import_reviews=False)

		self.assertEqual((status["webshop"]["reviews"], status["webshop"]["wishlist_items"]), (0, 1))
		product = self.get_product(self.item_code)
		self.assertFalse(frappe.db.exists("Product Review", {"variant": product.name}))

	def test_running_the_extras_again_adds_nothing(self):
		self.add_website_item(self.item_code, f"again-{self.suffix}", website_image="/files/one.jpg")
		self.add_row("Item Review", item=self.item_code, user=SHOPPER, rating=1)
		self.add_row("Wishlist Item", parent=SHOPPER, parenttype="Wishlist", item_code=self.item_code)
		self.run_import([self.item_code])
		redirects = frappe.db.count("Website Route Redirect")

		counts = webshop_migration.apply_webshop_extras([self.item_code])

		self.assertEqual((counts["reviews"], counts["wishlist_items"]), (0, 0))
		self.assertEqual(self.get_images(self.item_code), ["/files/one.jpg"])
		self.assertEqual(frappe.db.count("Website Route Redirect"), redirects)

	def test_the_store_starts_on_webshops_company_price_list_and_warehouse(self):
		company = frappe.db.get_value("Warehouse", self.warehouse, "company")
		currency = frappe.db.get_value("Company", company, "default_currency")
		frappe.db.set_value("Price List", self.default_price_list, "currency", currency)
		warehouse = frappe.new_doc("Warehouse", warehouse_name=f"Web {self.suffix}", company=company)
		warehouse.insert()
		for index in range(50):
			self.add_website_item(f"{self.item_code}-{index}", f"w-{index}", website_warehouse=warehouse.name)
		for field, value in {"company": company, "price_list": self.default_price_list}.items():
			frappe.db.delete("Singles", {"doctype": "Webshop Settings", "field": field})
			frappe.qb.into("Singles").columns("doctype", "field", "value").insert(
				"Webshop Settings", field, value
			).run()

		store = get_existing_store(frappe.new_doc("Commera Settings"))
		self.assertEqual((store["company"], store["price_list"]), (company, self.default_price_list))
		self.assertEqual(store["warehouse"], warehouse.name)

		frappe.db.set_single_value("Commera Settings", "ecommerce_warehouse", None)
		adopt_existing_company("Webshop Store", company, self.default_price_list)
		self.assertEqual(
			frappe.db.get_single_value("Commera Settings", "ecommerce_warehouse"), warehouse.name
		)

		warehouse.db_set("disabled", 1)
		self.assertNotEqual(webshop_migration.get_webshop_warehouse(company), warehouse.name)


class TestSwitchOffWebshop(ProductOnboardingTestCase):
	def switch_off(self, installed_apps, required_apps=None):
		with (
			patch.object(frappe, "get_installed_apps", return_value=installed_apps),
			patch.object(
				frappe,
				"get_hooks",
				side_effect=lambda hook, app_name=None: (required_apps or {}).get(app_name, []),
			),
			patch.object(webshop_migration, "remove_from_installed_apps") as remove,
		):
			webshop_migration.switch_off_webshop()
		return [call.args[0] for call in remove.call_args_list]

	def test_only_webshop_leaves_the_site(self):
		self.assertEqual(self.switch_off(["frappe", "erpnext", "payments", "webshop"]), ["webshop"])

	def test_a_site_without_webshop_is_left_alone(self):
		self.assertEqual(self.switch_off(["frappe", "erpnext", "payments"]), [])

	def test_an_app_that_still_needs_webshop_stops_the_install(self):
		with self.assertRaisesRegex(frappe.ValidationError, "lms"):
			self.switch_off(["frappe", "payments", "webshop", "lms"], {"lms": ["frappe/webshop"]})

	def test_an_app_that_needs_only_payments_keeps_working(self):
		self.assertEqual(
			self.switch_off(["frappe", "payments", "webshop", "lms"], {"lms": ["frappe/payments"]}),
			["webshop"],
		)
