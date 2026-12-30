# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Tests for the Ecommerce-tab backend: the Style Attribute Variant image/price/stock methods,
# the bulk variant pricing API and the batched stock reader. Real-DB, auto-rolled-back.

from unittest.mock import patch

import frappe
from erpnext.controllers.item_variant import create_variant
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from commera.api.admin.catalog import (
	create_product,
	get_attribute_values,
	get_product,
	receive_product_stock,
	set_product_published,
	set_restock_level,
	set_variant_price,
	set_variant_published,
	update_product,
)
from commera.api.admin.desk_forms import get_stock_for_items
from commera.api.admin.inventory import LOW_STOCK_THRESHOLD, get_inventory, receive_stock
from commera.api.admin.inventory import set_stock as set_stock_counts
from commera.api.admin.orders import get_overview
from commera.api.admin.variant_pricing import set_variant_prices
from commera.catalog.card_prices import get_card_price
from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	DEFAULT_OPTION_VALUE,
	DEFAULT_SIZE_VALUE,
	SIZE_ATTRIBUTE,
)
from commera.catalog.pricing import get_size_prices
from commera.catalog.publish import get_publish_blockers
from commera.commera.doctype.bulk_publish_variants.bulk_publish_variants import (
	set_variants_published,
)
from commera.platform.roles import COMMERA_ADMIN
from commera.search.price_sync import PENDING_PRICES_FLAG
from commera.storefront.cache import is_domain_dirty

# "L" is deliberately unused by the variant under test, leaving a second leaf SKU available.
ATTRIBUTE_VALUES = ["S", "M", "L"]
SIZES = ["S", "M"]


class ProductOnboardingTestCase(IntegrationTestCase):
	def setUp(self):
		self.suffix = frappe.generate_hash(length=6).upper()
		self.default_price_list = self.make_price_list("Default")
		self.sale_price_list = self.make_price_list("Sale")
		self.warehouse = frappe.db.get_value("Warehouse", {"is_group": 0}, "name")
		settings = frappe.get_doc("Commera Settings")
		settings.default_price_list = self.default_price_list
		settings.sale_price_list = self.sale_price_list
		settings.ecommerce_warehouse = self.warehouse
		settings.save()
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

		self.attribute = self.make_item_attribute()
		self.item_group = self.make_item_group()
		self.item_template = self.make_item_template()
		self.size_item_codes = [self.make_size_item(size) for size in SIZES]
		self.variant = self.make_style_attribute_variant(dict(zip(SIZES, self.size_item_codes, strict=True)))

	def make_price_list(self, label):
		price_list = frappe.new_doc("Price List")
		price_list.price_list_name = f"Onboarding {label} {self.suffix}"
		price_list.currency = frappe.defaults.get_global_default("currency") or "INR"
		price_list.selling = 1
		price_list.enabled = 1
		price_list.insert()
		return price_list.name

	def make_item_group(self):
		item_group = frappe.new_doc("Item Group")
		item_group.item_group_name = f"Onboarding Group {self.suffix}"
		item_group.parent_item_group = "All Item Groups"
		item_group.is_group = 0
		# commera makes the storefront display name mandatory on Item Group.
		item_group.custom_displayname = item_group.item_group_name
		item_group.insert()
		return item_group.name

	def make_item_attribute(self):
		attribute = frappe.new_doc("Item Attribute")
		attribute.attribute_name = f"Onboarding Size {self.suffix}"
		for attribute_value in ATTRIBUTE_VALUES:
			attribute.append(
				"item_attribute_values", {"attribute_value": attribute_value, "abbr": attribute_value}
			)
		attribute.insert()
		return attribute.name

	def make_item_template(self):
		item = frappe.new_doc("Item")
		item.item_code = f"ONB-TEMPLATE-{frappe.generate_hash(length=8).upper()}"
		item.item_name = item.item_code
		item.item_group = self.item_group
		item.stock_uom = "Nos"
		item.is_stock_item = 1
		item.has_variants = 1
		item.variant_based_on = "Item Attribute"
		item.append("attributes", {"attribute": self.attribute})
		item.insert()
		return item.name

	def make_size_item(self, size, item_template=None):
		size_item = create_variant(item_template or self.item_template, {self.attribute: size})
		size_item.insert()
		return size_item.name

	def make_plain_item(self):
		item = frappe.new_doc("Item")
		item.item_code = f"ONB-PLAIN-{frappe.generate_hash(length=8).upper()}"
		item.item_name = item.item_code
		item.item_group = self.item_group
		item.stock_uom = "Nos"
		item.is_stock_item = 1
		item.insert()
		return item.name

	def make_style_attribute_variant(self, sizes_by_item_code, item_template=None):
		item_template = item_template or self.item_template
		configurator = frappe.new_doc("Style Attribute Configurator")
		configurator.item_template = item_template
		configurator.item_attribute = self.attribute
		configurator.insert(ignore_if_duplicate=True)

		attribute_value = frappe.generate_hash(length=6).upper()
		variant = frappe.new_doc("Style Attribute Variant")
		variant.configurator = configurator.name
		variant.item_style = item_template
		variant.attribute_value = attribute_value
		variant.display_name = f"Colour {attribute_value}"
		for size, item_code in sizes_by_item_code.items():
			variant.append("sizes", {"size": size, "item_code": item_code})
		variant.insert()
		return variant

	def make_file(self):
		file_doc = frappe.new_doc("File")
		# Identical content would be deduplicated onto one file_url, collapsing two "different" images.
		file_doc.file_name = f"{frappe.generate_hash(length=8)}.txt"
		file_doc.content = frappe.generate_hash(length=16)
		file_doc.is_private = 0
		file_doc.insert()
		return file_doc.file_url

	def get_price(self, item_code, price_list):
		return frappe.db.get_value(
			"Item Price", {"item_code": item_code, "price_list": price_list}, "price_list_rate"
		)


class TestVariantImages(ProductOnboardingTestCase):
	def test_add_images_appends_one_row_per_url(self):
		file_urls = [self.make_file(), self.make_file()]
		self.variant.add_images(file_urls)

		self.variant.reload()
		self.assertEqual([row.image for row in self.variant.images], file_urls)

	def test_add_images_accepts_a_json_string(self):
		file_url = self.make_file()
		self.variant.add_images(frappe.as_json([file_url]))

		self.variant.reload()
		self.assertEqual([row.image for row in self.variant.images], [file_url])

	def test_add_images_refuses_a_file_the_user_cannot_read_like_a_missing_one(self):
		private_file = frappe.new_doc("File")
		private_file.file_name = f"{frappe.generate_hash(length=8)}.txt"
		private_file.content = frappe.generate_hash(length=16)
		private_file.is_private = 1
		private_file.insert()
		create_user("zz-variant-images@example.com", COMMERA_ADMIN)

		messages = []
		with self.set_user("zz-variant-images@example.com"):
			for file_url in (private_file.file_url, "/files/never-uploaded.png"):
				with self.assertRaises(frappe.ValidationError) as refusal:
					self.variant.add_images([file_url])
				messages.append(str(refusal.exception).replace(file_url, "<url>"))

		self.assertEqual(messages[0], messages[1])
		self.variant.reload()
		self.assertEqual(self.variant.images, [])

	def test_remove_image_drops_only_the_matching_row(self):
		kept_url, removed_url = self.make_file(), self.make_file()
		self.variant.add_images([kept_url, removed_url])

		self.variant.remove_image(removed_url)

		self.variant.reload()
		self.assertEqual([row.image for row in self.variant.images], [kept_url])

	def test_remove_image_rejects_a_url_not_on_the_variant(self):
		self.variant.add_images([self.make_file()])

		with self.assertRaises(frappe.ValidationError):
			self.variant.remove_image("/files/not-on-this-variant.png")

		self.variant.reload()
		self.assertEqual(len(self.variant.images), 1)

	def test_clear_images_empties_the_table(self):
		self.variant.add_images([self.make_file(), self.make_file()])

		self.variant.clear_images()

		self.variant.reload()
		self.assertEqual(self.variant.images, [])

	def test_a_priced_variant_with_sizes_publishes_without_images(self):
		set_variant_price(self.variant.name, sale_rate=100)

		set_variant_published(self.variant.name, 1)

		self.assertEqual(frappe.db.get_value("Style Attribute Variant", self.variant.name, "is_published"), 1)

	def test_clearing_images_keeps_the_variant_published(self):
		self.variant.add_images([self.make_file()])
		self.variant.reload()
		self.variant.is_published = 1
		self.variant.save()

		self.variant.clear_images()

		self.assertEqual(frappe.db.get_value("Style Attribute Variant", self.variant.name, "is_published"), 1)

	def test_a_variant_without_sizes_still_cannot_publish(self):
		self.variant.sizes = []
		self.variant.is_published = 1
		self.variant.save()

		self.assertEqual(frappe.db.get_value("Style Attribute Variant", self.variant.name, "is_published"), 0)


class TestPublishReadiness(ProductOnboardingTestCase):
	"""A color goes live only when a shopper can pay for every size of it."""

	def make_second_variant(self):
		item_code = self.make_size_item("L")
		return self.make_style_attribute_variant({"L": item_code})

	def test_an_unpriced_variant_cannot_be_published(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Add a price before publishing"):
			set_variant_published(self.variant.name, 1)

		self.assertFalse(frappe.db.get_value("Style Attribute Variant", self.variant.name, "is_published"))

	def test_the_product_page_names_the_missing_price(self):
		blockers = get_product(self.item_template)["variants"][0]["blockers"]

		self.assertEqual(blockers, ["Add a price before publishing"])

	def test_one_unpriced_size_blocks_its_color(self):
		set_variant_price(self.variant.name, sale_rate=100)
		frappe.db.delete("Item Price", {"item_code": self.size_item_codes[1]})

		self.assertEqual(
			get_publish_blockers([self.variant.name]), {self.variant.name: ["Add a price before publishing"]}
		)

	def test_a_default_list_price_alone_is_a_price(self):
		set_variant_price(self.variant.name, default_rate=120)

		self.assertEqual(get_publish_blockers([self.variant.name]), {self.variant.name: []})

	def test_publishing_the_product_skips_the_unpriced_color_and_says_why(self):
		set_variant_price(self.variant.name, sale_rate=100)
		unpriced = self.make_second_variant()

		result = set_product_published(self.item_template, 1)

		self.assertEqual(result["updated"], [self.variant.attribute_value])
		self.assertEqual(
			result["skipped"],
			[{"option": unpriced.attribute_value, "blockers": ["Add a price before publishing"]}],
		)

	def test_bulk_publishing_skips_the_unpriced_color(self):
		set_variant_price(self.variant.name, sale_rate=100)
		unpriced = self.make_second_variant()

		set_variants_published(1, [self.variant.name, unpriced.name])

		self.assertTrue(frappe.db.get_value("Style Attribute Variant", self.variant.name, "is_published"))
		self.assertFalse(frappe.db.get_value("Style Attribute Variant", unpriced.name, "is_published"))


class TestProductPublishedEvent(ProductOnboardingTestCase):
	def test_only_showing_a_hidden_option_reports_it(self):
		set_variant_price(self.variant.name, sale_rate=100)
		with patch("commera.api.admin.catalog.telemetry.capture") as capture:
			set_variant_published(self.variant.name, 1)
			set_variant_published(self.variant.name, 1)
			set_variant_published(self.variant.name, 0)

		capture.assert_called_once_with("product_published")

	def test_publishing_a_product_reports_once_for_all_its_options(self):
		second = self.make_style_attribute_variant({"L": self.make_size_item("L")})
		for variant in (self.variant.name, second.name):
			set_variant_price(variant, sale_rate=100)
		with patch("commera.api.admin.catalog.telemetry.capture") as capture:
			set_product_published(self.item_template, 1)
			set_product_published(self.item_template, 1)

		capture.assert_called_once_with("product_published")

	def test_a_product_whose_options_are_all_skipped_reports_nothing(self):
		with patch("commera.api.admin.catalog.telemetry.capture") as capture:
			result = set_product_published(self.item_template, 1)

		self.assertEqual(result["updated"], [])
		capture.assert_not_called()


class TestSizePrices(ProductOnboardingTestCase):
	def test_save_size_prices_creates_a_row_per_size_and_price_list(self):
		small, medium = self.size_item_codes

		counts = self.variant.save_size_prices(
			[
				{"item_code": small, "default_rate": 100, "sale_rate": 80},
				{"item_code": medium, "default_rate": 120, "sale_rate": 90},
			]
		)

		self.assertEqual(counts, {"created": 4, "updated": 0})
		self.assertEqual(self.get_price(small, self.default_price_list), 100)
		self.assertEqual(self.get_price(small, self.sale_price_list), 80)
		self.assertEqual(self.get_price(medium, self.default_price_list), 120)
		self.assertEqual(self.get_price(medium, self.sale_price_list), 90)

	def test_save_size_prices_updates_the_existing_row_instead_of_adding_one(self):
		small = self.size_item_codes[0]
		self.variant.save_size_prices([{"item_code": small, "default_rate": 100}])

		counts = self.variant.save_size_prices([{"item_code": small, "default_rate": 150}])

		self.assertEqual(counts, {"created": 0, "updated": 1})
		self.assertEqual(
			frappe.db.count("Item Price", {"item_code": small, "price_list": self.default_price_list}), 1
		)
		self.assertEqual(self.get_price(small, self.default_price_list), 150)

	def test_save_size_prices_leaves_a_blank_rate_alone(self):
		# A blank cell in the price grid means "not my business", never "delete this price".
		small = self.size_item_codes[0]
		self.variant.save_size_prices([{"item_code": small, "default_rate": 100, "sale_rate": 80}])

		counts = self.variant.save_size_prices([{"item_code": small, "default_rate": 100}])

		self.assertEqual(counts, {"created": 0, "updated": 0})
		self.assertEqual(self.get_price(small, self.sale_price_list), 80)

	def test_save_size_prices_rejects_an_item_that_is_not_a_size_of_this_variant(self):
		foreign_item_code = self.make_plain_item()

		with self.assertRaises(frappe.ValidationError):
			self.variant.save_size_prices([{"item_code": foreign_item_code, "default_rate": 100}])

		self.assertFalse(self.get_price(foreign_item_code, self.default_price_list))

	def test_get_size_prices_reads_back_what_save_size_prices_wrote(self):
		small, medium = self.size_item_codes
		self.variant.save_size_prices(
			[
				{"item_code": small, "default_rate": 100, "sale_rate": 80},
				{"item_code": medium, "default_rate": 120},
			]
		)

		size_prices = self.variant.get_size_prices()

		self.assertEqual(size_prices["default_price_list"], self.default_price_list)
		self.assertEqual(size_prices["sale_price_list"], self.sale_price_list)
		self.assertEqual(
			size_prices["sizes"],
			[
				{"size": "S", "item_code": small, "default_rate": 100, "sale_rate": 80},
				{"size": "M", "item_code": medium, "default_rate": 120, "sale_rate": None},
			],
		)


class TestCompareAtNotBelowPrice(ProductOnboardingTestCase):
	def test_save_size_prices_refuses_a_compare_at_below_the_price(self):
		small = self.size_item_codes[0]

		with self.assertRaises(frappe.ValidationError):
			self.variant.save_size_prices([{"item_code": small, "default_rate": 1000, "sale_rate": 1200}])

		self.assertFalse(self.get_price(small, self.default_price_list))

	def test_save_size_prices_checks_a_new_compare_at_against_the_stored_price(self):
		small = self.size_item_codes[0]
		self.variant.save_size_prices([{"item_code": small, "default_rate": 1200, "sale_rate": 1000}])

		with self.assertRaises(frappe.ValidationError):
			self.variant.save_size_prices([{"item_code": small, "default_rate": 900}])

		self.assertEqual(self.get_price(small, self.default_price_list), 1200)

	def test_an_empty_price_saves_the_discounted_price_on_both_lists(self):
		set_variant_price(self.variant.name, default_rate=1299, sale_rate=999)

		set_variant_price(self.variant.name, default_rate=999, sale_rate=999)

		rates = (
			self.get_price(self.size_item_codes[0], self.sale_price_list),
			self.get_price(self.size_item_codes[0], self.default_price_list),
		)
		card = get_card_price([rates])
		self.assertEqual((card["effective_price"], card["default_price"]), (999, None))


class TestSetVariantPrices(ProductOnboardingTestCase):
	def test_prices_every_leaf_sku_under_the_template(self):
		counts = set_variant_prices(self.item_template, default_rate=200, sale_rate=150)

		self.assertEqual(counts, {"created": 4, "updated": 0, "skipped": 0, "queued": 0})
		for item_code in self.size_item_codes:
			self.assertEqual(self.get_price(item_code, self.default_price_list), 200)
			self.assertEqual(self.get_price(item_code, self.sale_price_list), 150)

	def test_existing_prices_are_skipped_unless_overwrite_is_asked_for(self):
		set_variant_prices(self.item_template, default_rate=200)

		counts = set_variant_prices(self.item_template, default_rate=300)

		self.assertEqual(counts, {"created": 0, "updated": 0, "skipped": 2, "queued": 0})
		self.assertEqual(self.get_price(self.size_item_codes[0], self.default_price_list), 200)

	def test_an_expired_price_is_not_an_existing_price(self):
		set_variant_prices(self.item_template, default_rate=200)
		expired = {"valid_from": add_days(today(), -30), "valid_upto": add_days(today(), -1)}
		for item_code in self.size_item_codes:
			name = frappe.db.get_value("Item Price", {"item_code": item_code})
			frappe.get_doc("Item Price", name).update(expired).save()

		counts = set_variant_prices(self.item_template, default_rate=300)

		self.assertEqual(counts, {"created": 2, "updated": 0, "skipped": 0, "queued": 0})
		item_code = self.size_item_codes[0]
		self.assertEqual(get_size_prices([item_code])[item_code]["default_rate"], 300)

	def test_overwrite_existing_rewrites_the_stale_rows(self):
		set_variant_prices(self.item_template, default_rate=200)
		# Drop what the inserts queued, so only the overwrite can reindex or bump below.
		frappe.db.after_rollback.run()
		modified_before = frappe.get_all(
			"Item Price", {"item_code": ("in", self.size_item_codes)}, pluck="modified"
		)

		counts = set_variant_prices(self.item_template, default_rate=300, overwrite_existing=1)

		self.assertEqual(counts, {"created": 0, "updated": 2, "skipped": 0, "queued": 0})
		for item_code in self.size_item_codes:
			self.assertEqual(self.get_price(item_code, self.default_price_list), 300)
		# The set-based write fires no Item Price hook, so it must do their work itself.
		self.assertTrue(is_domain_dirty(("prices",)))
		self.assertEqual(
			frappe.local.flags.get(PENDING_PRICES_FLAG),
			{(item_code, self.default_price_list) for item_code in self.size_item_codes},
		)
		modified_after = frappe.get_all(
			"Item Price", {"item_code": ("in", self.size_item_codes)}, pluck="modified"
		)
		self.assertGreater(min(modified_after), max(modified_before))

	def test_a_blank_rate_writes_nothing_at_all(self):
		counts = set_variant_prices(self.item_template, default_rate=0, sale_rate=None)

		self.assertEqual(counts, {"created": 0, "updated": 0, "skipped": 0, "queued": 0})
		self.assertFalse(frappe.db.exists("Item Price", {"item_code": self.size_item_codes[0]}))

	def test_a_variant_name_from_another_template_prices_nothing(self):
		# The client sends variant names; a stale or forged one must not reach this template's SKUs.
		foreign_template = self.make_item_template()
		foreign_variant = self.make_style_attribute_variant(
			{"S": self.make_size_item("S", foreign_template)}, item_template=foreign_template
		)

		counts = set_variant_prices(
			self.item_template, default_rate=200, style_attribute_variant_list=[foreign_variant.name]
		)

		self.assertEqual(counts, {"created": 0, "updated": 0, "skipped": 0, "queued": 0})
		self.assertFalse(frappe.db.exists("Item Price", {"price_list": self.default_price_list}))

	def test_only_the_named_variant_gets_priced(self):
		second_variant_item_code = self.make_size_item("L")
		second_variant = self.make_style_attribute_variant({"L": second_variant_item_code})

		counts = set_variant_prices(
			self.item_template, default_rate=200, style_attribute_variant_list=[second_variant.name]
		)

		self.assertEqual(counts["created"], 1)
		self.assertEqual(self.get_price(second_variant_item_code, self.default_price_list), 200)
		self.assertFalse(self.get_price(self.size_item_codes[0], self.default_price_list))

	def test_the_template_item_carries_the_audit_comment(self):
		set_variant_prices(self.item_template, default_rate=200)

		comments = frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Item", "reference_name": self.item_template},
			pluck="content",
		)
		self.assertTrue(any("Bulk pricing by" in comment for comment in comments))


class TestSetStock(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		self.small = self.size_item_codes[0]
		receive_stock({self.small: 5}, {self.small: 25})

	def get_stock(self):
		return get_stock_for_items([self.small])[self.small]

	def test_saves_every_size_of_a_color_at_once(self):
		medium = self.size_item_codes[1]
		set_stock_counts(
			[
				{"item_code": self.small, "quantity": 2, "expected_quantity": 5},
				{"item_code": medium, "quantity": 7, "expected_quantity": 0},
			]
		)
		self.assertEqual(get_stock_for_items([self.small, medium]), {self.small: 2, medium: 7})

	def test_one_stale_size_saves_none_of_them(self):
		medium = self.size_item_codes[1]
		receive_stock({medium: 1})
		with self.assertRaisesRegex(frappe.ValidationError, "changed to 1 while"):
			set_stock_counts(
				[
					{"item_code": self.small, "quantity": 9, "expected_quantity": 5},
					{"item_code": medium, "quantity": 4, "expected_quantity": 0},
				]
			)
		self.assertEqual(get_stock_for_items([self.small, medium]), {self.small: 5, medium: 1})

	def get_stock_entry_types(self):
		return frappe.get_all(
			"Stock Entry",
			filters=[["Stock Entry Detail", "item_code", "=", self.small], ["docstatus", "=", 1]],
			pluck="stock_entry_type",
			order_by="creation asc",
		)

	def test_books_only_the_difference_up_down_and_to_zero(self):
		set_stock(self.small, 8, expected_quantity=5)
		self.assertEqual(self.get_stock(), 8)
		set_stock(self.small, 2, expected_quantity=8)
		self.assertEqual(self.get_stock(), 2)
		set_stock(self.small, 0, expected_quantity=2)
		self.assertEqual(self.get_stock(), 0)

		changes = frappe.get_all(
			"Stock Ledger Entry",
			filters={"item_code": self.small, "warehouse": self.warehouse, "is_cancelled": 0},
			pluck="actual_qty",
		)
		self.assertCountEqual(changes, [5, 3, -6, -2])

	def test_stocks_a_size_that_never_had_any(self):
		medium = self.size_item_codes[1]
		set_stock(medium, 4, expected_quantity=0)
		self.assertEqual(get_stock_for_items([medium])[medium], 4)

	def test_a_size_received_at_no_cost_can_be_lowered(self):
		medium = self.size_item_codes[1]
		receive_stock({medium: 3})
		set_stock(medium, 1, expected_quantity=3)
		self.assertEqual(get_stock_for_items([medium])[medium], 1)

	def test_refuses_when_the_count_moved_since_the_page_loaded(self):
		receive_stock({self.small: 1})
		with self.assertRaisesRegex(frappe.ValidationError, "Stock changed to 6 while"):
			set_stock(self.small, 10, expected_quantity=5)
		self.assertEqual(self.get_stock(), 6)

	def test_a_retry_or_an_unchanged_count_books_nothing(self):
		set_stock(self.small, 2, expected_quantity=5)
		set_stock(self.small, 2, expected_quantity=5)
		self.assertEqual(self.get_stock(), 2)
		self.assertEqual(self.get_stock_entry_types(), ["Material Receipt", "Material Issue"])

	def test_rejects_a_fraction_of_an_item_sold_whole(self):
		with self.assertRaisesRegex(frappe.ValidationError, "whole number"):
			set_stock(self.small, 2.5, expected_quantity=5)
		self.assertEqual(self.get_stock(), 5)

	def test_rejects_a_negative_count_and_an_item_the_store_does_not_sell(self):
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be negative"):
			set_stock(self.small, -1, expected_quantity=5)
		with self.assertRaisesRegex(frappe.ValidationError, "Not a sellable size"):
			set_stock(self.make_plain_item(), 5, expected_quantity=0)

	def test_commera_admin_can_lower_stock_and_others_cannot(self):
		with self.set_user(create_user("set-stock-admin@example.com", COMMERA_ADMIN).name):
			set_stock(self.small, 3, expected_quantity=5)
		with (
			self.set_user(create_user("set-stock-none@example.com").name),
			self.assertRaises(frappe.PermissionError),
		):
			set_stock(self.small, 1, expected_quantity=3)
		self.assertEqual(self.get_stock(), 3)


class TestReceiveStock(ProductOnboardingTestCase):
	def test_a_retried_receipt_with_the_same_key_books_one_stock_entry(self):
		"""A seller resubmits after a lost response: the retry must not take the stock in twice."""
		small = self.size_item_codes[0]
		first = receive_stock({small: 3}, request_key="zz-receipt")
		self.assertEqual(receive_stock({small: "3.0"}, request_key="zz-receipt"), first)
		with self.assertRaisesRegex(frappe.ValidationError, "different booking details"):
			receive_stock({small: 4}, request_key="zz-receipt")
		self.assertEqual(get_stock_for_items([small])[small], 3)

	def test_each_stock_receipt_endpoint_has_its_own_request_key_scope(self):
		small = self.size_item_codes[0]
		key = "zz-shared-receipt"
		inventory_entry = receive_stock({small: 1}, request_key=key)["stock_entries"][0]
		catalog_entry = receive_product_stock(self.variant.name, {small: 2}, request_key=key)["stock_entry"]
		desk_entry = self.variant.receive_stock({small: 3}, request_key=key)

		self.assertEqual(len({inventory_entry, catalog_entry, desk_entry}), 3)
		self.assertEqual(get_stock_for_items([small])[small], 6)

	def test_rejects_an_item_that_is_not_a_size_of_this_variant(self):
		with self.assertRaises(frappe.ValidationError):
			self.variant.receive_stock({self.make_plain_item(): 5})

	def test_rejects_an_all_zero_receipt(self):
		with self.assertRaises(frappe.ValidationError):
			self.variant.receive_stock({self.size_item_codes[0]: 0})

	def test_rejects_a_negative_quantity(self):
		with self.assertRaises(frappe.ValidationError):
			self.variant.receive_stock({self.size_item_codes[0]: -1})

	def test_submits_a_material_receipt_that_get_stock_for_items_can_see(self):
		small, medium = self.size_item_codes

		stock_entry_name = self.variant.receive_stock({small: 7, medium: 0}, {small: 25})

		stock_entry = frappe.get_doc("Stock Entry", stock_entry_name)
		self.assertEqual(stock_entry.docstatus, 1)
		self.assertEqual(stock_entry.stock_entry_type, "Material Receipt")
		self.assertEqual(len(stock_entry.items), 1)
		self.assertEqual(stock_entry.items[0].item_code, small)
		self.assertEqual(stock_entry.items[0].qty, 7)
		self.assertEqual(stock_entry.items[0].t_warehouse, self.warehouse)

		stock_by_item_code = get_stock_for_items([small, medium])
		self.assertEqual(stock_by_item_code[small], 7)
		self.assertEqual(stock_by_item_code[medium], 0)


class TestUpdateProduct(ProductOnboardingTestCase):
	def test_a_blank_title_is_refused_rather_than_ignored(self):
		original_title = frappe.db.get_value("Item", self.item_template, "item_name")

		for blank in ("", "   "):
			with self.subTest(title=blank):
				with self.assertRaises(frappe.ValidationError):
					update_product(self.item_template, title=blank)

		self.assertEqual(frappe.db.get_value("Item", self.item_template, "item_name"), original_title)

	def test_the_framework_would_have_kept_the_old_title_without_complaining(self):
		"""Item backfills a blank item_name from the item_code, so a cleared title reports success silently."""
		item = frappe.get_doc("Item", self.item_template)
		item.item_name = "Cotton Shirt"
		item.save()

		item.item_name = ""
		item.save()

		self.assertEqual(item.item_name, self.item_template)

	def test_a_real_title_still_saves_trimmed(self):
		update_product(self.item_template, title="  Cotton Shirt  ")

		self.assertEqual(frappe.db.get_value("Item", self.item_template, "item_name"), "Cotton Shirt")

	def test_an_omitted_title_leaves_the_stored_one_alone(self):
		update_product(self.item_template, title="Cotton Shirt")

		update_product(self.item_template, description="Soft and light")

		self.assertEqual(frappe.db.get_value("Item", self.item_template, "item_name"), "Cotton Shirt")


class TestRestockLevel(ProductOnboardingTestCase):
	def get_levels(self):
		product = get_product(self.item_template)
		levels = {
			size["item_code"]: size["restock_level"] for row in product["variants"] for size in row["sizes"]
		}
		return product["restock_level"], levels

	def test_one_size_gets_its_own_level_and_the_others_keep_theirs(self):
		first, second = self.size_item_codes

		set_restock_level(self.item_template, 12, item_codes=[first])

		shared_level, levels = self.get_levels()
		self.assertIsNone(shared_level)
		self.assertEqual(levels[first], 12)
		self.assertEqual(levels[second], LOW_STOCK_THRESHOLD)

	def test_without_item_codes_every_size_gets_the_level(self):
		set_restock_level(self.item_template, 12)

		shared_level, levels = self.get_levels()
		self.assertEqual(shared_level, 12)
		self.assertEqual(set(levels.values()), {12})

	def test_an_item_outside_the_product_or_an_empty_list_is_refused(self):
		for item_codes in ([self.size_item_codes[0], "Not A Size"], []):
			with self.subTest(item_codes=item_codes):
				with self.assertRaises(frappe.ValidationError):
					set_restock_level(self.item_template, 12, item_codes=item_codes)

		self.assertEqual(self.get_levels()[0], LOW_STOCK_THRESHOLD)


class TestRunningLowPanel(ProductOnboardingTestCase):
	"""Home's "Running low" panel and the Inventory screen's low filter have to be one list."""

	def setUp(self):
		super().setUp()
		self.well_stocked_item_code, self.running_low_item_code = self.size_item_codes
		self.variant.receive_stock({self.well_stocked_item_code: LOW_STOCK_THRESHOLD + 20})
		self.variant.receive_stock({self.running_low_item_code: 1})

	def get_item_codes(self, **filters):
		return {row["item_code"] for row in get_inventory(page_length=1000, **filters)["rows"]}

	def test_every_panel_row_is_actually_running_low(self):
		panel = get_overview()["running_low"]

		for row in panel:
			with self.subTest(item_code=row["item_code"]):
				self.assertEqual(row["availability"], "Low")
				self.assertLessEqual(row["stock"], LOW_STOCK_THRESHOLD)
				self.assertGreater(row["stock"], 0)

	def test_the_panel_never_lists_a_size_the_inventory_screen_does_not(self):
		low_item_codes = self.get_item_codes(availability="low")

		for row in get_overview()["running_low"]:
			with self.subTest(item_code=row["item_code"]):
				self.assertIn(row["item_code"], low_item_codes)

	def test_a_well_stocked_size_is_on_the_inventory_screen_but_never_running_low(self):
		self.assertIn(self.well_stocked_item_code, self.get_item_codes())
		self.assertNotIn(self.well_stocked_item_code, self.get_item_codes(availability="low"))

		panel_item_codes = {row["item_code"] for row in get_overview()["running_low"]}
		self.assertNotIn(self.well_stocked_item_code, panel_item_codes)

	def test_a_size_just_under_the_threshold_is_what_the_low_filter_is_for(self):
		self.assertIn(self.running_low_item_code, self.get_item_codes(availability="low"))


class TestCreateProduct(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		self.colour_attribute = self.make_named_attribute("Colour", ["Crimson", "Teal"])

	def make_named_attribute(self, label, values):
		attribute = frappe.new_doc("Item Attribute")
		attribute.attribute_name = f"Onboarding {label} {self.suffix}"
		for value in values:
			attribute.append("item_attribute_values", {"attribute_value": value, "abbr": value[:3].upper()})
		attribute.insert()
		return attribute.name

	def add_product(self, colours, sizes, combinations=None):
		return create_product(
			title=f"Onboarding Product {frappe.generate_hash(length=6).upper()}",
			category=self.item_group,
			options=[
				{"attribute": self.colour_attribute, "values": colours},
				{"attribute": SIZE_ATTRIBUTE, "values": sizes},
			],
			combinations=combinations,
		)

	def get_sizes_by_option(self, item_template):
		return {
			variant["option"]: sorted(size["size"] for size in variant["sizes"])
			for variant in get_product(item_template)["variants"]
		}

	def test_a_colour_only_gets_the_sizes_it_is_stocked_in(self):
		product = self.add_product(
			["Crimson", "Teal"],
			["S", "M", "L"],
			[["Crimson", "S"], ["Crimson", "M"], ["Crimson", "L"], ["Teal", "M"]],
		)

		self.assertEqual(
			self.get_sizes_by_option(product["name"]),
			{"Crimson": ["L", "M", "S"], "Teal": ["M"]},
		)
		# The full grid would be six. The two Teal sizes nobody stocks must not exist as Items at all.
		self.assertEqual(frappe.db.count("Item", {"variant_of": product["name"]}), 4)

	def test_a_colour_with_no_sizes_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.add_product(["Crimson", "Teal"], ["S"], [["Crimson", "S"], ["Teal"]])

	def test_one_colour_spelled_two_ways_stays_one_colour(self):
		# ERPNext matches attribute values case-insensitively, so the second pass would collide.
		product = self.add_product(["Crimson", "crimson"], ["S", "M"], [["Crimson", "S"], ["crimson", "M"]])

		self.assertEqual(self.get_sizes_by_option(product["name"]), {"Crimson": ["M", "S"]})

	def test_options_and_combinations_accept_a_json_string(self):
		product = create_product(
			title=f"Onboarding Product {frappe.generate_hash(length=6).upper()}",
			category=self.item_group,
			options=frappe.as_json(
				[
					{"attribute": self.colour_attribute, "values": ["Crimson", "Teal"]},
					{"attribute": SIZE_ATTRIBUTE, "values": ["S"]},
				]
			),
			combinations=frappe.as_json([["Teal", "S"]]),
		)

		self.assertEqual(self.get_sizes_by_option(product["name"]), {"Teal": ["S"]})

	def test_a_colour_the_owner_typed_joins_the_attribute(self):
		product = self.add_product(["Saffron"], ["S"])

		self.assertIn("Saffron", [row["value"] for row in get_attribute_values(self.colour_attribute)])
		self.assertEqual(self.get_sizes_by_option(product["name"]), {"Saffron": ["S"]})

	def test_get_attribute_values_sorts_other_values_a_to_z(self):
		# On an attribute this run owns — the shared "Size" attribute carries whatever values other
		# products have added to it.
		attribute = self.make_named_attribute("Order", ["Medium", "alpha", "Zulu"])

		self.assertEqual(
			[row["value"] for row in get_attribute_values(attribute)], ["alpha", "Medium", "Zulu"]
		)

	def test_get_attribute_values_puts_sizes_in_size_order(self):
		attribute = self.make_named_attribute("Fit", ["M", "XL", "10", "One", "XS", "8", "Free"])

		self.assertEqual(
			[row["value"] for row in get_attribute_values(attribute)],
			["8", "10", "XS", "M", "XL", "Free", "One"],
		)


class TestCreateSingleItemProduct(ProductOnboardingTestCase):
	"""A book has neither a colour nor a size. Both axes are still written underneath — see the note
	above DEFAULT_OPTION_VALUE in api/admin/catalog.py."""

	def setUp(self):
		super().setUp()
		self.format_attribute = self.make_named_attribute("Format", ["Paperback", "Hardcover"])

	def make_named_attribute(self, label, values):
		attribute = frappe.new_doc("Item Attribute")
		attribute.attribute_name = f"Onboarding {label} {self.suffix}"
		for value in values:
			attribute.append("item_attribute_values", {"attribute_value": value, "abbr": value[:3].upper()})
		attribute.insert()
		return attribute.name

	def get_sizes_by_option(self, item_template):
		return {
			variant["option"]: sorted(size["size"] for size in variant["sizes"])
			for variant in get_product(item_template)["variants"]
		}

	def add_book(self, **kwargs):
		kwargs.setdefault("title", f"Onboarding Book {frappe.generate_hash(length=6).upper()}")
		kwargs.setdefault("category", self.item_group)
		kwargs.setdefault("sale_price", 100)
		return create_product(**kwargs)

	def test_a_book_sold_in_two_formats_gets_one_hidden_size_per_format(self):
		book = self.add_book(
			options=[{"attribute": self.format_attribute, "values": ["Paperback", "Hardcover"]}]
		)

		self.assertEqual(
			self.get_sizes_by_option(book["name"]),
			{"Paperback": [DEFAULT_SIZE_VALUE], "Hardcover": [DEFAULT_SIZE_VALUE]},
		)

	def test_a_book_with_no_options_at_all_falls_back_to_a_single_hidden_axis(self):
		book = self.add_book()

		self.assertEqual(self.get_sizes_by_option(book["name"]), {DEFAULT_OPTION_VALUE: [DEFAULT_SIZE_VALUE]})
		self.assertTrue(frappe.db.exists("Item Attribute", DEFAULT_OPTION_ATTRIBUTE))

	def test_the_leaf_item_carries_a_real_size_attribute_row(self):
		book = self.add_book(options=[{"attribute": self.format_attribute, "values": ["Paperback"]}])

		leaf_item_codes = frappe.get_all("Item", filters={"variant_of": book["name"]}, pluck="name")
		self.assertEqual(len(leaf_item_codes), 1)
		self.assertEqual(
			frappe.db.get_value(
				"Item Variant Attribute",
				{"parent": leaf_item_codes[0], "attribute": SIZE_ATTRIBUTE},
				"attribute_value",
			),
			DEFAULT_SIZE_VALUE,
		)

	def test_the_leaf_item_is_sellable_rather_than_a_template(self):
		"""ERPNext refuses a has_variants template on a Quotation, so the cart's item_code must be
		the leaf — checkout reads it straight off the cart line."""
		book = self.add_book(options=[{"attribute": self.format_attribute, "values": ["Paperback"]}])

		leaf_item_code = frappe.get_all("Item", filters={"variant_of": book["name"]}, pluck="name")[0]
		self.assertFalse(frappe.db.get_value("Item", leaf_item_code, "has_variants"))
		self.assertTrue(frappe.db.get_value("Item", book["name"], "has_variants"))

	def test_a_sizeless_product_has_nothing_blocking_publication(self):
		"""An empty sizes table unpublishes the variant on its own (unpublish_if_incomplete_data),
		so the hidden size has to satisfy the publish blockers too."""
		book = self.add_book(options=[{"attribute": self.format_attribute, "values": ["Paperback"]}])

		blockers = get_product(book["name"])["variants"][0]["blockers"]
		self.assertEqual(blockers, [])

	def test_a_product_without_a_photo_goes_live(self):
		book = self.add_book(options=[{"attribute": self.format_attribute, "values": ["Paperback"]}])

		result = set_product_published(book["name"], 1)

		self.assertEqual(result["skipped"], [])
		self.assertTrue(all(variant["is_published"] for variant in get_product(book["name"])["variants"]))

	def test_a_half_filled_size_grid_is_still_the_owner_forgetting_a_row(self):
		with self.assertRaises(frappe.ValidationError):
			self.add_book(
				options=[
					{"attribute": self.format_attribute, "values": ["Paperback", "Hardcover"]},
					{"attribute": SIZE_ATTRIBUTE, "values": ["S"]},
				],
				combinations=[["Paperback", "S"], ["Hardcover"]],
			)


def set_stock(item_code, quantity, expected_quantity):
	return set_stock_counts(
		[{"item_code": item_code, "quantity": quantity, "expected_quantity": expected_quantity}]
	)
