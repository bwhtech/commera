# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Integration tests for gift card products, discounts, digital checkout, fulfillment, scheduling, and emails.

from __future__ import annotations

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.data import cint, flt, today

from commera.catalog.pricing import upsert_item_prices
from commera.catalog.stock import get_available_stocks
from commera.checkout.stock import validate_stock_available
from commera.gift_cards.products import get_active_item_price_rate
from commera.platform.roles import COMMERA_ADMIN, COMMERA_USER
from commera.sdk import catalog
from commera.sdk.types import CatalogItem, Product, ProductCard
from commera.tests.test_order_access import make_staff_user


class TestGiftCardProductsAndCatalog(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		self.admin_user = make_staff_user(COMMERA_ADMIN)
		self.basic_staff = make_staff_user(COMMERA_USER)

	def assert_shape(self, result: dict, shape):
		self.assertEqual(set(result), shape.__required_keys__ | shape.__optional_keys__)

	def test_create_gift_card_product_configures_non_stock_tax_exempt_liability_denominations(self):
		from commera.api.admin.gift_cards import create_gift_card_product
		from commera.gift_cards.accounting import ensure_gift_card_accounting

		title = f"ZZ Gift Card {frappe.generate_hash(length=6)}"
		frappe.set_user(self.basic_staff)
		with self.assertRaises(frappe.PermissionError):
			create_gift_card_product(title=title, denominations=[25, 50])

		frappe.set_user(self.admin_user)
		result = create_gift_card_product(
			title=title,
			denominations=[100, 25, 50],
			expiry_days=365,
			template_suffix="birthday",
			publish=1,
		)

		frappe.set_user("Administrator")
		accounts = ensure_gift_card_accounting()
		settings = frappe.get_cached_doc("Commera Settings")
		template = frappe.get_doc("Item", result["item_template"])

		self.assertEqual(cint(template.is_stock_item), 0)
		self.assertEqual(cint(template.commera_is_gift_card), 1)
		self.assertEqual(cint(template.commera_gift_card_expiry_days), 365)
		self.assertEqual(template.commera_gift_card_template_suffix, "birthday")
		self.assertEqual(
			next(
				(row.income_account for row in template.item_defaults if row.company == accounts["company"]),
				None,
			),
			accounts["liability_account"],
		)
		self.assertIn(
			accounts["tax_exempt_item_tax_template"],
			[row.item_tax_template for row in template.taxes],
		)

		self.assertEqual([flt(row["amount"]) for row in result["variants"]], [25.0, 50.0, 100.0])
		for row in result["variants"]:
			variant = frappe.get_doc("Item", row["item_code"])
			self.assertEqual(cint(variant.is_stock_item), 0)
			self.assertEqual(cint(variant.commera_is_gift_card), 1)
			self.assertEqual(cint(variant.commera_gift_card_expiry_days), 365)
			self.assertEqual(variant.commera_gift_card_template_suffix, "birthday")
			self.assertEqual(
				next(
					(
						default.income_account
						for default in variant.item_defaults
						if default.company == accounts["company"]
					),
					None,
				),
				accounts["liability_account"],
			)
			self.assertIn(
				accounts["tax_exempt_item_tax_template"],
				[tax.item_tax_template for tax in variant.taxes],
			)
			default_rate = frappe.db.get_value(
				"Item Price",
				{"item_code": variant.name, "price_list": settings.default_price_list},
				"price_list_rate",
			)
			self.assertEqual(flt(default_rate), flt(row["amount"]))

		# Unlimited stock without any Bin rows.
		variant_codes = [row["item_code"] for row in result["variants"]]
		self.assertEqual(frappe.db.count("Bin", {"item_code": ("in", variant_codes)}), 0)
		stocks = get_available_stocks(variant_codes, settings.ecommerce_warehouse)
		for code in variant_codes:
			self.assertEqual(stocks[code]["unlimited"], 1)
			self.assertEqual(stocks[code]["in_stock"], 1)
		validate_stock_available([{"variant": {"item_code": variant_codes[0]}, "qty": 99}])

		# Catalog SDK exposes is_gift_card on Product, ProductCard, and CatalogItem.
		product = catalog.get_product(result["handle"])
		self.assertIsNotNone(product)
		self.assert_shape(product, Product)
		self.assertTrue(product["is_gift_card"])
		self.assertEqual([flt(variant["price"]) for variant in product["variants"]], [25.0, 50.0, 100.0])
		for variant in product["variants"]:
			self.assertTrue(variant["available"])
			self.assertIsNone(variant["quantity_available"])
			self.assertIsNone(variant["compare_at_price"])

		cards = catalog.get_product_cards_for([result["variant"]])
		self.assertEqual(len(cards), 1)
		self.assert_shape(cards[0], ProductCard)
		self.assertTrue(cards[0]["is_gift_card"])
		self.assertTrue(cards[0]["price_varies"])

		catalog_items = catalog.get_items(variant_codes)
		self.assert_shape(catalog_items[variant_codes[0]], CatalogItem)
		self.assertTrue(catalog_items[variant_codes[0]]["is_gift_card"])
		self.assertTrue(catalog_items[variant_codes[0]]["unlimited"])

	def test_gift_card_product_omits_stock_tracking_in_admin_catalog_and_inventory(self):
		from commera.api.admin.analytics import read_inventory_report_rows
		from commera.api.admin.catalog import (
			get_product,
			get_products,
			receive_product_stock,
			set_restock_level,
		)
		from commera.api.admin.gift_cards import create_gift_card_product
		from commera.api.admin.inventory import get_inventory, receive_stock, set_stock

		frappe.set_user(self.admin_user)
		title = f"ZZ Unlimited Gift Card {frappe.generate_hash(length=6)}"
		result = create_gift_card_product(title=title, denominations=[50, 100], publish=1)
		template = result["item_template"]
		variant_name = result["variant"]
		item_code = result["variants"][0]["item_code"]

		detail = get_product(template)
		self.assertFalse(detail["tracks_stock"])
		self.assertTrue(detail["is_gift_card"])
		self.assertIsNone(detail["restock_level"])
		for size in detail["variants"][0]["sizes"]:
			self.assertIsNone(size["stock"])
			self.assertEqual(size["committed"], 0)
			self.assertIsNone(size["restock_level"])

		listed = get_products(search=title)["products"]
		self.assertEqual(len(listed), 1)
		self.assertFalse(listed[0]["tracks_stock"])
		self.assertIsNone(listed[0]["stock"])
		self.assertIsNone(listed[0]["stock_status"])
		self.assertEqual(listed[0]["variants_out"], 0)
		self.assertEqual(listed[0]["variants_low"], 0)

		out_filtered = get_products(search=title, conditions=[["stock_status", "=", "out"]])["products"]
		self.assertEqual(out_filtered, [])

		inventory = get_inventory(search=title)
		self.assertEqual(inventory["rows"], [])
		self.assertEqual(inventory["total"], 0)
		self.assertEqual(inventory["tab_counts"], {"low": 0, "out": 0})

		report_item_codes = {row[0] for row in read_inventory_report_rows()}
		self.assertNotIn(item_code, report_item_codes)

		for call in (
			lambda: set_stock([{"item_code": item_code, "quantity": 5, "expected_quantity": 0}]),
			lambda: receive_stock({item_code: 5}),
			lambda: receive_product_stock(variant_name, {item_code: 5}),
			lambda: set_restock_level(template, 5),
		):
			with self.assertRaisesRegex(frappe.ValidationError, "Stock is not tracked"):
				call()

	def make_amounts(self, amounts=(500, 2500)) -> dict:
		from commera.api.admin.gift_cards import create_gift_card_product

		frappe.set_user(self.admin_user)
		title = f"ZZ Amounts GC {frappe.generate_hash(length=6)}"
		return create_gift_card_product(title=title, denominations=list(amounts), expiry_days=90, publish=1)

	def get_amount_prices(self, product: dict) -> dict[str, float]:
		variants = catalog.get_product(product["handle"])["variants"]
		return {variant["size"]: variant["price"] for variant in variants}

	def save_amounts(self, product: dict, *labels: str):
		from commera.api.admin.catalog import save_product_options

		options = [{"attribute": "Denomination", "values": list(labels)}]
		save_product_options(product["item_template"], options=options)

	def test_a_gift_card_price_cannot_be_edited(self):
		from commera.api.admin.catalog import (
			save_all_variant_values,
			save_product_prices,
			set_variant_price,
		)
		from commera.api.admin.variant_pricing import set_variant_prices

		product = self.make_amounts()
		size_prices = [{"item_code": product["variants"][0]["item_code"], "default_rate": 600}]
		for call in (
			lambda: set_variant_price(product["variant"], default_rate=600, sale_rate=600),
			lambda: save_all_variant_values(product["item_template"], default_rate=600),
			lambda: save_product_prices(product["variant"], size_prices),
			lambda: set_variant_prices(product["item_template"], default_rate=600, overwrite_existing=1),
		):
			with self.assertRaisesRegex(frappe.ValidationError, "sells for its amount"):
				call()
		self.assertEqual(self.get_amount_prices(product), {"500": 500, "2500": 2500})

	def test_an_added_amount_is_priced_and_set_up_like_the_first_ones(self):
		product = self.make_amounts()
		self.save_amounts(product, "500", "600", "2500")

		self.assertEqual(self.get_amount_prices(product), {"500": 500, "600": 600, "2500": 2500})
		codes = {
			variant["size"]: variant["id"] for variant in catalog.get_product(product["handle"])["variants"]
		}
		first, added = (frappe.get_doc("Item", codes[label]) for label in ("500", "600"))
		for field in ("commera_is_gift_card", "commera_gift_card_expiry_days", "is_stock_item"):
			self.assertEqual(added.get(field), first.get(field), field)
		self.assertEqual(
			[(row.company, row.income_account) for row in added.item_defaults],
			[(row.company, row.income_account) for row in first.item_defaults],
		)
		self.assertEqual(
			[row.item_tax_template for row in added.taxes], [row.item_tax_template for row in first.taxes]
		)

	def test_adding_an_amount_back_restores_its_price(self):
		"""Repairs an amount repriced before its price was locked to it."""
		product = self.make_amounts()
		settings = frappe.get_cached_doc("Commera Settings")
		wrong = product["variants"][1]["item_code"]
		for price_list in (settings.default_price_list, settings.sale_price_list):
			upsert_item_prices({(wrong, price_list): 600})
		self.assertEqual(self.get_amount_prices(product)["2500"], 600)

		self.save_amounts(product, "500")
		self.save_amounts(product, "500", "2500")
		self.assertEqual(self.get_amount_prices(product), {"500": 500, "2500": 2500})

	def test_an_amount_must_be_a_number(self):
		product = self.make_amounts()
		for label in ("Gold", "0", "-5", "inf"):
			with (
				self.subTest(label=label),
				self.assertRaisesRegex(frappe.ValidationError, "is not an amount"),
			):
				self.save_amounts(product, "500", label)

	def test_the_edit_prices_screen_leaves_gift_cards_out(self):
		from commera.api.admin.catalog import get_pricing_rows

		product = self.make_amounts()
		for sort_by in ("updated", "price"):
			listed = get_pricing_rows(search=product["item_template"], sort_by=sort_by)
			self.assertEqual((listed["rows"], listed["total"]), ([], 0))

	def test_compare_at_sale_pricing_is_blocked_on_gift_card_items(self):
		from commera.api.admin.gift_cards import create_gift_card_product

		frappe.set_user(self.admin_user)
		result = create_gift_card_product(
			title=f"ZZ No Compare At {frappe.generate_hash(length=6)}",
			denominations=[100],
		)
		item_code = result["variants"][0]["item_code"]

		frappe.set_user("Administrator")
		settings = frappe.get_cached_doc("Commera Settings")
		self.assertTrue(settings.default_price_list)
		self.assertTrue(settings.sale_price_list)
		if settings.sale_price_list == settings.default_price_list:
			sale_list = frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": f"ZZ GC Sale {frappe.generate_hash(length=6)}",
					"currency": frappe.db.get_value("Price List", settings.default_price_list, "currency"),
					"selling": 1,
				}
			).insert(ignore_permissions=True)
			frappe.db.set_single_value("Commera Settings", "sale_price_list", sale_list.name)
			frappe.clear_document_cache("Commera Settings", "Commera Settings")
			settings = frappe.get_cached_doc("Commera Settings")

		# Direct Item Price insert on sale_price_list lower than default_price_list is blocked.
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item_code,
					"price_list": settings.sale_price_list,
					"price_list_rate": 80,
					"selling": 1,
				}
			).insert()

		# Bulk upsert_item_prices with sale_rate < default_rate is also blocked.
		with self.assertRaises(frappe.ValidationError):
			upsert_item_prices(
				{(item_code, settings.sale_price_list): 80.0},
				item_template=result["item_template"],
				overwrite_existing=True,
			)

		# Equal sale rate (no compare-at discount) is allowed, then raising default_rate above it is blocked.
		equal_price = frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": settings.sale_price_list,
				"price_list_rate": 100,
				"selling": 1,
			}
		).insert()
		self.assertEqual(flt(equal_price.price_list_rate), 100.0)

		# A price with a start date wins over an undated one.
		equal_price.db_set("valid_from", None)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": settings.sale_price_list,
				"price_list_rate": 110,
				"selling": 1,
				"valid_from": today(),
			}
		).insert()
		self.assertEqual(get_active_item_price_rate(item_code, settings.sale_price_list), 110)

		default_price_name = frappe.db.get_value(
			"Item Price",
			{"item_code": item_code, "price_list": settings.default_price_list},
			"name",
		)
		default_price = frappe.get_doc("Item Price", default_price_name)
		default_price.price_list_rate = 120
		with self.assertRaises(frappe.ValidationError):
			default_price.save()

	def test_bulk_price_upsert_blocks_market_compare_at_sale_on_gift_card(self):
		from commera.api.admin.gift_cards import create_gift_card_product
		from commera.catalog.pricing import upsert_item_prices
		from commera.platform.store_config import get_store_currency

		currency = get_store_currency()
		suffix = frappe.generate_hash(length=6)
		compare_at_list = frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": f"ZZ Market GC Compare {suffix}",
				"currency": currency,
				"selling": 1,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		sale_list = frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": f"ZZ Market GC Sale {suffix}",
				"currency": currency,
				"selling": 1,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Commera Market",
				"market_name": f"ZZ GC Market {suffix}",
				"code": f"gc{suffix}".lower()[:12],
				"enabled": 1,
				"currency": currency,
				"compare_at_price_list": compare_at_list.name,
				"sale_price_list": sale_list.name,
				"default_language": "en",
				"countries": [{"country": "Canada"}],
			}
		).insert(ignore_permissions=True)

		result = create_gift_card_product(
			title=f"ZZ Market Guard GC {suffix}",
			denominations=[100],
		)
		item_code = result["variants"][0]["item_code"]

		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": compare_at_list.name,
				"price_list_rate": 100.0,
				"selling": 1,
			}
		).insert(ignore_permissions=True)
		sale_price = frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": sale_list.name,
				"price_list_rate": 100.0,
				"selling": 1,
			}
		).insert(ignore_permissions=True)

		with self.assertRaisesRegex(frappe.ValidationError, "Compare-at sale pricing is not allowed"):
			upsert_item_prices(
				{(item_code, sale_list.name): 80.0},
				item_template=result["item_template"],
				overwrite_existing=True,
			)
		self.assertEqual(flt(frappe.db.get_value("Item Price", sale_price.name, "price_list_rate")), 100.0)


class TestGiftCardDiscountsAndPurchaseGL(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		self.addCleanup(frappe.clear_document_cache, "Selling Settings", "Selling Settings")
		self.admin_user = make_staff_user(COMMERA_ADMIN)

	def make_gift_card_product(self, denominations=(100,)):
		from commera.api.admin.gift_cards import create_gift_card_product

		frappe.set_user(self.admin_user)
		created = create_gift_card_product(
			title=f"ZZ Discount GC {frappe.generate_hash(length=6)}",
			denominations=list(denominations),
			publish=1,
		)
		frappe.set_user("Administrator")
		return created

	def make_physical_item(self, rate: float = 50.0) -> str:
		settings = frappe.get_cached_doc("Commera Settings")
		item_code = f"ZZ-PHYS-{frappe.generate_hash(length=8)}"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item_code,
				"item_name": item_code,
				"item_group": frappe.get_all("Item Group", {"is_group": 0}, pluck="name", limit=1)[0],
				"stock_uom": "Nos",
				"is_stock_item": 1,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": settings.default_price_list,
				"price_list_rate": rate,
				"selling": 1,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": settings.company,
				"items": [
					{
						"item_code": item_code,
						"t_warehouse": settings.ecommerce_warehouse,
						"qty": 20,
						"basic_rate": rate,
					}
				],
			}
		).insert(ignore_permissions=True).submit()
		return item_code

	def make_cart_quotation(self, items: list[dict], *, discount_codes: str | None = None):
		from commera.checkout.quotation import new_cart_quotation
		from commera.tests.test_admin_customers import make_customer

		settings = frappe.get_cached_doc("Commera Settings")
		customer = frappe.get_doc("Customer", make_customer())
		quotation = new_cart_quotation(customer, f"{frappe.generate_hash(length=8)}@example.com", None)
		quotation.selling_price_list = settings.default_price_list
		quotation.custom_discount_codes = discount_codes
		for row in items:
			quotation.append(
				"items",
				{
					"item_code": row["item_code"],
					"qty": row.get("qty", 1),
					"warehouse": settings.ecommerce_warehouse,
					**(
						{"custom_line_attributes": frappe.as_json(row["attributes"], indent=None)}
						if row.get("attributes")
						else {}
					),
				},
			)
		quotation.insert(ignore_permissions=True)
		return quotation

	def get_gl_net_debit(self, account: str, company: str) -> float:
		from frappe.query_builder.functions import Sum

		gl = frappe.qb.DocType("GL Entry")
		row = (
			frappe.qb.from_(gl)
			.select((Sum(gl.debit) - Sum(gl.credit)).as_("net_debit"))
			.where((gl.company == company) & (gl.account == account) & (gl.is_cancelled == 0))
			.run(as_dict=True)
		)
		return flt(row[0].net_debit if row and row[0].net_debit is not None else 0.0, 2)

	def test_storewide_collection_and_targeted_discount_exclusions(self):
		from commera.discounts.pricing import refresh_code_discounts
		from commera.platform.store_config import get_store_company, get_store_currency

		currency = get_store_currency(get_store_company())
		gc_product = self.make_gift_card_product((100,))
		gc_item = gc_product["variants"][0]["item_code"]
		gc_item_group = frappe.db.get_value("Item", gc_item, "item_group")
		shirt = self.make_physical_item(rate=50.0)

		frappe.db.set_single_value("Commera Gift Card Settings", "allow_targeted_discounts_on_gift_cards", 0)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")

		# 1. Storewide automatic order discount excludes gift cards and does not count gift card toward minimum.
		order_discount = frappe.get_doc(
			{
				"doctype": "Commera Discount",
				"title": f"ZZ Order10 {frappe.generate_hash(length=5)}",
				"method": "Automatic",
				"discount_type": "Amount Off Order",
				"value_type": "Percentage",
				"value": 10,
				"minimum_requirement": "Subtotal",
				"minimum_subtotal": 80,
				"currency": currency,
				"enabled": 1,
			}
		).insert()

		# Shirt (50) + Gift Card (100) = 150 total, but eligible non-GC subtotal is only 50 < 80 minimum!
		mixed_quote = self.make_cart_quotation([{"item_code": shirt}, {"item_code": gc_item}])
		self.assertEqual(flt(mixed_quote.custom_code_order_discount), 0.0)

		# Lower minimum to 40: 10% applies ONLY to the 50 shirt (= 5.0), NOT the 100 gift card (= 15.0)!
		order_discount.minimum_subtotal = 40
		order_discount.save()
		refresh_code_discounts(mixed_quote)
		self.assertEqual(flt(mixed_quote.custom_code_order_discount), 5.0)
		order_discount.enabled = 0
		order_discount.save()

		# 2. Collection-wide (Item Group) product discount code excludes gift cards even when targeted toggle is ON.
		collection_code = f"COLL{frappe.generate_hash(length=6).upper()}"
		collection_discount = frappe.get_doc(
			{
				"doctype": "Commera Discount",
				"title": collection_code,
				"method": "Code",
				"discount_type": "Amount Off Products",
				"applies_to": "Specific Products",
				"value_type": "Percentage",
				"value": 20,
				"currency": currency,
				"enabled": 1,
				"targets": [{"role": "Applies To", "target_type": "Item Group", "target": gc_item_group}],
			}
		)
		collection_discount.flags.code = collection_code
		collection_discount.insert()

		gc_quote = self.make_cart_quotation([{"item_code": gc_item}], discount_codes=collection_code)
		self.assertEqual(flt(gc_quote.items[0].custom_code_discount), 0.0)

		# 3. Targeted Item discount is excluded while allow_targeted_discounts_on_gift_cards == 0...
		target_code = f"TARG{frappe.generate_hash(length=6).upper()}"
		targeted_discount = frappe.get_doc(
			{
				"doctype": "Commera Discount",
				"title": target_code,
				"method": "Code",
				"discount_type": "Amount Off Products",
				"applies_to": "Specific Products",
				"value_type": "Percentage",
				"value": 20,
				"currency": currency,
				"enabled": 1,
				"targets": [
					{"role": "Applies To", "target_type": "Item", "target": gc_product["item_template"]}
				],
			}
		)
		targeted_discount.flags.code = target_code
		targeted_discount.insert()

		gc_quote.custom_discount_codes = target_code
		refresh_code_discounts(gc_quote)
		self.assertEqual(flt(gc_quote.items[0].custom_code_discount), 0.0)

		# ...and applies once allow_targeted_discounts_on_gift_cards == 1, while collection-wide still stays excluded.
		frappe.db.set_single_value("Commera Gift Card Settings", "allow_targeted_discounts_on_gift_cards", 1)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")

		refresh_code_discounts(gc_quote)
		self.assertEqual(flt(gc_quote.items[0].custom_code_discount), 20.0)
		self.assertEqual(flt(gc_quote.items[0].rate), 80.0)

		gc_quote.custom_discount_codes = collection_code
		refresh_code_discounts(gc_quote)
		self.assertEqual(flt(gc_quote.items[0].custom_code_discount), 0.0)

	def test_discounted_gift_card_purchase_books_full_liability_and_promotional_expense_gl(self):
		from commera.gift_cards.accounting import (
			ensure_gift_card_accounting,
			get_gift_card_liability_gl_balance,
			post_gift_card_payment_entry,
		)
		from commera.orders.invoicing import create_sales_invoice
		from commera.platform.compat import _make_sales_order
		from commera.platform.store_config import get_store_company, get_store_currency
		from commera.tests.test_admin_orders import ensure_fiscal_year

		ensure_fiscal_year()
		company = get_store_company()
		currency = get_store_currency(company)
		accounts = ensure_gift_card_accounting(company)

		frappe.db.set_single_value("Commera Gift Card Settings", "allow_targeted_discounts_on_gift_cards", 1)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")

		gc_product = self.make_gift_card_product((100,))
		gc_item = gc_product["variants"][0]["item_code"]
		shirt = self.make_physical_item(rate=100.0)

		promo_code = f"GCPROMO{frappe.generate_hash(length=5).upper()}"
		promo = frappe.get_doc(
			{
				"doctype": "Commera Discount",
				"title": promo_code,
				"method": "Code",
				"discount_type": "Amount Off Products",
				"applies_to": "Specific Products",
				"value_type": "Percentage",
				"value": 20,
				"currency": currency,
				"enabled": 1,
				"targets": [{"role": "Applies To", "target_type": "Item", "target": gc_item}],
			}
		)
		promo.flags.code = promo_code
		promo.insert()

		for enable_discount_accounting in (0, 1):
			with self.subTest(enable_discount_accounting=enable_discount_accounting):
				frappe.db.set_single_value(
					"Selling Settings", "enable_discount_accounting", enable_discount_accounting
				)
				frappe.clear_document_cache("Selling Settings", "Selling Settings")

				liability_before = get_gift_card_liability_gl_balance(company, accounts["liability_account"])
				expense_before = self.get_gl_net_debit(accounts["promotional_expense_account"], company)

				quotation = self.make_cart_quotation([{"item_code": gc_item}], discount_codes=promo_code)
				self.assertEqual(flt(quotation.items[0].rate), 80.0)
				self.assertEqual(flt(quotation.grand_total), 80.0)
				quotation.submit()

				sales_order = _make_sales_order(quotation.name, ignore_permissions=True)
				sales_order.delivery_date = sales_order.transaction_date
				sales_order.insert(ignore_permissions=True)
				sales_order.submit()

				sales_invoice = create_sales_invoice(sales_order, "Cash", 80.0, f"REF-{sales_order.name}")
				self.assertEqual(flt(sales_invoice.grand_total), 80.0)
				self.assertEqual(flt(sales_invoice.total_taxes_and_charges), 0.0)

				liability_after_buy = get_gift_card_liability_gl_balance(
					company, accounts["liability_account"]
				)
				expense_after_buy = self.get_gl_net_debit(accounts["promotional_expense_account"], company)
				self.assertEqual(flt(liability_after_buy - liability_before, 2), 100.0)
				self.assertEqual(flt(expense_after_buy - expense_before, 2), 20.0)

				# Digital fulfillment issues the gift card at full $100 face value (not discounted $80).
				from commera.gift_cards.fulfillment import fulfill_order_gift_cards

				issued = fulfill_order_gift_cards(sales_order.name)
				self.assertEqual(len(issued), 1)
				issued_card = frappe.get_doc("Commera Gift Card", issued[0])
				self.assertEqual(flt(issued_card.initial_value), 100.0)
				self.assertEqual(flt(issued_card.balance), 100.0)

				# Spending the full $100 face value zeroes out the Gift Card Liability GL delta.
				spend_quote = self.make_cart_quotation([{"item_code": shirt}])
				spend_quote.submit()
				spend_order = _make_sales_order(spend_quote.name, ignore_permissions=True)
				spend_order.delivery_date = spend_order.transaction_date
				spend_order.insert(ignore_permissions=True)
				spend_order.submit()
				spend_invoice = frappe.get_doc(
					{
						"doctype": "Sales Invoice",
						"company": company,
						"customer": spend_order.customer,
						"currency": currency,
						"items": [
							{
								"item_code": shirt,
								"qty": 1,
								"rate": 100.0,
								"sales_order": spend_order.name,
								"so_detail": spend_order.items[0].name,
							}
						],
					}
				).insert(ignore_permissions=True)
				spend_invoice.submit()
				post_gift_card_payment_entry(spend_invoice, 100.0, payment_type="Receive")

				liability_after_spend = get_gift_card_liability_gl_balance(
					company, accounts["liability_account"]
				)
				self.assertEqual(flt(liability_after_spend - liability_before, 2), 0.0)


class TestGiftCardCheckoutShippingCodAndFulfillment(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		self.admin_user = make_staff_user(COMMERA_ADMIN)

	def make_gift_card_item(self, amount: float = 500.0) -> str:
		from commera.api.admin.gift_cards import create_gift_card_product

		frappe.set_user(self.admin_user)
		created = create_gift_card_product(
			title=f"ZZ Checkout GC {frappe.generate_hash(length=6)}",
			denominations=[amount],
			publish=1,
		)
		frappe.set_user("Administrator")
		return created["variants"][0]["item_code"]

	def make_physical_item(self, rate: float = 100.0, weight: float = 1.5) -> str:
		settings = frappe.get_cached_doc("Commera Settings")
		item_code = f"ZZ-SHIP-{frappe.generate_hash(length=8)}"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item_code,
				"item_name": item_code,
				"item_group": frappe.get_all("Item Group", {"is_group": 0}, pluck="name", limit=1)[0],
				"stock_uom": "Nos",
				"is_stock_item": 1,
				"weight_per_unit": weight,
				"weight_uom": "Kg",
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": settings.default_price_list,
				"price_list_rate": rate,
				"selling": 1,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": settings.company,
				"items": [
					{
						"item_code": item_code,
						"t_warehouse": settings.ecommerce_warehouse,
						"qty": 20,
						"basic_rate": rate,
					}
				],
			}
		).insert(ignore_permissions=True).submit()
		return item_code

	def make_cart_quotation(self, items: list[dict], *, with_address: bool = False):
		from commera.checkout.addresses import add_customer_address
		from commera.checkout.quotation import new_cart_quotation
		from commera.tests.test_admin_customers import make_customer

		settings = frappe.get_cached_doc("Commera Settings")
		customer = frappe.get_doc("Customer", make_customer())
		quotation = new_cart_quotation(customer, f"{frappe.generate_hash(length=8)}@example.com", None)
		quotation.selling_price_list = settings.default_price_list
		for row in items:
			quotation.append(
				"items",
				{
					"item_code": row["item_code"],
					"qty": row.get("qty", 1),
					"warehouse": settings.ecommerce_warehouse,
				},
			)
		if with_address:
			address = add_customer_address(
				customer.name,
				{
					"address_type": "Shipping",
					"address_line1": "42 Digital Lane",
					"city": "Bengaluru",
					"country": "India",
					"phone": "9999988888",
				},
			)
			quotation.customer_address = address.name
			quotation.shipping_address_name = address.name
		quotation.insert(ignore_permissions=True)
		return quotation

	def make_tiered_shipping_rule(self, threshold: float = 300.0, charge: float = 50.0):
		from commera.platform.store_config import get_store_company
		from commera.tests.test_admin_orders import get_company_account

		company = get_store_company()
		rule = frappe.new_doc("Shipping Rule")
		rule.label = f"ZZ Tiered GC Ship {frappe.generate_hash(length=6)}"
		rule.shipping_rule_type = "Selling"
		rule.calculate_based_on = "Net Total"
		rule.company = company
		rule.account = get_company_account()
		rule.cost_center = frappe.db.get_value("Cost Center", {"company": company, "is_group": 0}, "name")
		rule.append("conditions", {"from_value": 0, "to_value": threshold - 0.01, "shipping_amount": charge})
		rule.append(
			"conditions",
			{"from_value": threshold, "to_value": 1000000, "shipping_amount": 0, "free_shipping": 1},
		)
		rule.insert(ignore_permissions=True)
		return rule

	def test_digital_only_and_mixed_cart_flags_shipping_and_cod_suppression(self):
		from commera.checkout.charges import get_cod_charge
		from commera.checkout.cod import COD_PAYMENT_MODE
		from commera.checkout.delivery import (
			get_cart_context,
			get_cart_shipping_options,
			is_delivery_unavailable,
		)
		from commera.checkout.delivery_settings import get_free_delivery
		from commera.checkout.gateways import get_checkout_payment_methods
		from commera.checkout.payments import open_checkout
		from commera.checkout.placement import place_cod_order
		from commera.checkout.summary import get_charge_summary
		from commera.checkout.totals import set_charges

		gc_item = self.make_gift_card_item(amount=500.0)
		physical_item = self.make_physical_item(rate=100.0, weight=1.5)

		rule = self.make_tiered_shipping_rule(threshold=300.0, charge=50.0)
		frappe.db.set_single_value("Commera Settings", "shipping_rule", rule.name)
		frappe.db.set_single_value("Commera Settings", "cod_enabled", 1)
		frappe.db.set_single_value("Commera Settings", "cod_charge_applicable_below", 2000)
		frappe.db.set_single_value("Commera Settings", "cod_charge", 40)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

		# 1. Digital-only gift card cart: flags set, shipping skipped (= 0), COD suppressed.
		digital_quote = self.make_cart_quotation([{"item_code": gc_item}])
		self.assertEqual(cint(digital_quote.commera_contains_gift_card), 1)
		self.assertEqual(cint(digital_quote.commera_digital_only), 1)
		self.assertEqual(cint(digital_quote.items[0].commera_is_gift_card), 1)

		set_charges(digital_quote)
		self.assertEqual(get_charge_summary(digital_quote)["shipping"], 0.0)
		self.assertIsNone(digital_quote.shipping_rule)
		self.assertEqual(get_cart_shipping_options(digital_quote), {"options": [], "digital_only": True})
		self.assertFalse(is_delivery_unavailable(digital_quote))
		self.assertEqual(
			get_free_delivery(digital_quote), {"free_delivery_above": None, "free_delivery_shortfall": 0}
		)
		self.assertEqual(get_cod_charge(digital_quote), 0.0)
		self.assertNotIn(COD_PAYMENT_MODE, get_checkout_payment_methods(digital_quote))

		with self.assertRaises(frappe.ValidationError):
			open_checkout(digital_quote, COD_PAYMENT_MODE)
		with self.assertRaises(frappe.ValidationError):
			place_cod_order(digital_quote.name)

		# 2. Mixed physical (100, 1.5kg) + gift card (500): shipping uses physical only (charge=50, weight=1.5).
		mixed_quote = self.make_cart_quotation(
			[{"item_code": physical_item, "qty": 1}, {"item_code": gc_item, "qty": 1}],
			with_address=True,
		)
		self.assertEqual(cint(mixed_quote.commera_contains_gift_card), 1)
		self.assertEqual(cint(mixed_quote.commera_digital_only), 0)

		set_charges(mixed_quote)
		self.assertEqual(get_charge_summary(mixed_quote)["shipping"], 50.0)
		self.assertEqual(flt(get_cart_context(mixed_quote)["weight"], 3), 1.5)
		self.assertEqual(flt(get_free_delivery(mixed_quote)["free_delivery_shortfall"], 2), 200.0)
		self.assertNotIn(COD_PAYMENT_MODE, get_checkout_payment_methods(mixed_quote))

		# 3. Physical-only cart still allows COD and computes normal shipping.
		physical_quote = self.make_cart_quotation([{"item_code": physical_item}], with_address=True)
		self.assertEqual(cint(physical_quote.commera_contains_gift_card), 0)
		self.assertEqual(cint(physical_quote.commera_digital_only), 0)
		self.assertIn(COD_PAYMENT_MODE, get_checkout_payment_methods(physical_quote))

	def test_mixed_order_excludes_gift_cards_from_picking_and_digital_only_becomes_fulfilled(self):
		from commera.api.admin.orders import fulfil_order
		from commera.gift_cards.ledger import issue as issue_gift_card
		from commera.orders.fulfilment_actions import start_packing_package
		from commera.orders.packages import read_order_packages
		from commera.orders.status import update_sales_order_ecommerce_status
		from commera.platform.compat import _make_sales_order
		from commera.tests.test_admin_orders import ensure_fiscal_year

		ensure_fiscal_year()
		gc_item = self.make_gift_card_item(amount=250.0)
		physical_item = self.make_physical_item(rate=100.0)

		# Mixed order: 1 physical item + 2 gift cards.
		mixed_quote = self.make_cart_quotation(
			[{"item_code": physical_item, "qty": 1}, {"item_code": gc_item, "qty": 2}],
			with_address=True,
		)
		mixed_quote.submit()
		mixed_order = _make_sales_order(mixed_quote.name, ignore_permissions=True)
		mixed_order.delivery_date = mixed_order.transaction_date
		mixed_order.insert(ignore_permissions=True)
		mixed_order.submit()

		self.assertEqual(cint(mixed_order.commera_contains_gift_card), 1)
		self.assertEqual(cint(mixed_order.commera_digital_only), 0)

		_packages, unfulfilled = read_order_packages(mixed_order.name, mixed_order.items)
		self.assertEqual([row["item_code"] for row in unfulfilled], [physical_item])

		# Fulfilling creates a Delivery Note containing ONLY the physical item (never the gift card).
		fulfil_result = fulfil_order(mixed_order.name)
		delivery_note = frappe.get_doc("Delivery Note", fulfil_result["delivery_note"])
		self.assertEqual([row.item_code for row in delivery_note.items], [physical_item])

		update_sales_order_ecommerce_status(mixed_order.name)
		self.assertEqual(
			frappe.db.get_value("Sales Order", mixed_order.name, "custom_ecommerce_status"),
			"Delivered",
		)

		# All-digital order: no physical lines to pack, transitions immediately to Fulfilled once cards issued.
		digital_quote = self.make_cart_quotation([{"item_code": gc_item, "qty": 2}])
		digital_quote.submit()
		digital_order = _make_sales_order(digital_quote.name, ignore_permissions=True)
		digital_order.delivery_date = digital_order.transaction_date
		digital_order.insert(ignore_permissions=True)
		digital_order.submit()

		self.assertEqual(cint(digital_order.commera_digital_only), 1)
		self.assertEqual(read_order_packages(digital_order.name, digital_order.items), ([], []))
		with self.assertRaises(frappe.ValidationError):
			start_packing_package(digital_order.name)

		update_sales_order_ecommerce_status(digital_order.name)
		self.assertEqual(
			frappe.db.get_value("Sales Order", digital_order.name, "custom_ecommerce_status"),
			"Order Received",
		)

		for unit_index in (1, 2):
			issue_gift_card(
				250.0,
				source="Purchased",
				sales_order=digital_order.name,
				sales_order_item=digital_order.items[0].name,
				item_code=gc_item,
				unit_index=unit_index,
				post_gl=0,
			)
		update_sales_order_ecommerce_status(digital_order.name)
		self.assertEqual(
			frappe.db.get_value("Sales Order", digital_order.name, "custom_ecommerce_status"),
			"Fulfilled",
		)


class TestGiftCardRecipientFulfillmentAndScheduler(IntegrationTestCase):
	def setUp(self):
		from unittest.mock import patch

		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		self.admin_user = make_staff_user(COMMERA_ADMIN)

		def enqueue_inline(method, enqueue_after_commit=False, queue=None, **kwargs):
			fn = frappe.get_attr(method) if isinstance(method, str) else method
			if enqueue_after_commit:
				frappe.db.after_commit.add(lambda: fn(**kwargs))
			else:
				fn(**kwargs)

		enqueue_patch = patch("commera.gift_cards.fulfillment.frappe.enqueue", side_effect=enqueue_inline)
		enqueue_patch.start()
		self.addCleanup(enqueue_patch.stop)

	def make_gift_card_item(
		self, amount: float = 100.0, expiry_days: int = 180, suffix: str = "classic"
	) -> str:
		from commera.api.admin.gift_cards import create_gift_card_product

		frappe.set_user(self.admin_user)
		created = create_gift_card_product(
			title=f"ZZ Fulfill GC {frappe.generate_hash(length=6)}",
			denominations=[amount],
			expiry_days=expiry_days,
			template_suffix=suffix,
			publish=1,
		)
		frappe.set_user("Administrator")
		return created["variants"][0]["item_code"]

	def make_paid_gift_card_order(
		self,
		item_code: str,
		*,
		qty: int = 1,
		attributes: dict | None = None,
		buyer_email: str = "buyer-gc@example.com",
		language: str | None = None,
	):
		from commera.checkout.quotation import new_cart_quotation
		from commera.orders.invoicing import create_sales_invoice
		from commera.platform.compat import _make_sales_order
		from commera.tests.test_admin_customers import make_customer
		from commera.tests.test_admin_orders import ensure_fiscal_year

		ensure_fiscal_year()
		settings = frappe.get_cached_doc("Commera Settings")
		customer = frappe.get_doc("Customer", make_customer())
		quotation = new_cart_quotation(customer, buyer_email, None)
		quotation.selling_price_list = settings.default_price_list
		if language:
			quotation.language = language
		quotation.append(
			"items",
			{
				"item_code": item_code,
				"qty": qty,
				"warehouse": settings.ecommerce_warehouse,
				**(
					{"custom_line_attributes": frappe.as_json(attributes, indent=None)}
					if attributes is not None
					else {}
				),
			},
		)
		quotation.insert(ignore_permissions=True)
		quotation.submit()

		sales_order = _make_sales_order(quotation.name, ignore_permissions=True)
		sales_order.delivery_date = sales_order.transaction_date
		sales_order.contact_email = buyer_email
		if language:
			sales_order.language = language
		sales_order.insert(ignore_permissions=True)
		sales_order.submit()
		create_sales_invoice(sales_order, "Cash", flt(sales_order.grand_total), f"PAY-{sales_order.name}")
		return sales_order.reload()

	def get_queued_emails_for_cards(self, card_names: list[str]) -> list[dict]:
		from email import message_from_string
		from email.header import decode_header, make_header

		queued = []
		for row in frappe.get_all(
			"Email Queue",
			filters={"reference_doctype": "Commera Gift Card", "reference_name": ("in", card_names)},
			fields=["name", "reference_name", "message"],
			order_by="creation asc, name asc",
		):
			mime = message_from_string(row.message)
			html = next(
				part.get_payload(decode=True).decode()
				for part in mime.walk()
				if part.get_content_type() == "text/html"
			)
			queued.append(
				{
					"card": row.reference_name,
					"recipients": frappe.get_all(
						"Email Queue Recipient", filters={"parent": row.name}, pluck="recipient"
					),
					"subject": str(make_header(decode_header(mime["Subject"]))),
					"html": html,
				}
			)
		return queued

	def test_recipient_line_attributes_validation_on_cart(self):
		from frappe.utils.data import add_days, today

		from commera.gift_cards.recipient import validate_recipient_attributes

		gc_item = self.make_gift_card_item(amount=50.0)

		# Valid recipient payload passes cleanly.
		future_date = str(add_days(today(), 10))
		validated = validate_recipient_attributes(
			{
				"send_to_recipient": "1",
				"recipient_email": "friend@example.com",
				"recipient_name": "Sara",
				"recipient_message": "Happy birthday!",
				"send_on": future_date,
				"timezone_offset": "-180",
			}
		)
		self.assertEqual(validated["send_to_recipient"], 1)
		self.assertEqual(validated["recipient_email"], "friend@example.com")
		self.assertEqual(validated["recipient_timezone_offset"], -180)

		# Missing email when send_to_recipient is enabled.
		with self.assertRaises(frappe.ValidationError):
			validate_recipient_attributes({"send_to_recipient": "1", "recipient_name": "No Email"})

		# Invalid email.
		with self.assertRaises(frappe.ValidationError):
			validate_recipient_attributes({"send_to_recipient": "1", "recipient_email": "not-an-email"})

		# Message > 250 characters.
		with self.assertRaises(frappe.ValidationError):
			validate_recipient_attributes(
				{
					"send_to_recipient": "1",
					"recipient_email": "friend@example.com",
					"recipient_message": "x" * 251,
				}
			)

		# Past send_on date and send_on > +365 days.
		with self.assertRaises(frappe.ValidationError):
			validate_recipient_attributes(
				{
					"send_to_recipient": "1",
					"recipient_email": "friend@example.com",
					"send_on": str(add_days(today(), -2)),
				}
			)
		with self.assertRaises(frappe.ValidationError):
			validate_recipient_attributes(
				{
					"send_to_recipient": "1",
					"recipient_email": "friend@example.com",
					"send_on": str(add_days(today(), 366)),
				}
			)

		# Invalid timezone offset outside UTC-14..UTC+14.
		with self.assertRaises(frappe.ValidationError):
			validate_recipient_attributes(
				{
					"send_to_recipient": "1",
					"recipient_email": "friend@example.com",
					"timezone_offset": "999",
				}
			)

		# CommeraCart rejects invalid recipient attributes on gift card lines.
		cart = frappe.get_doc(
			{
				"doctype": "Commera Cart",
				"cart_key": f"gc-cart-{frappe.generate_hash(length=10)}",
				"lines": [
					{
						"item_code": gc_item,
						"qty": 1,
						"attributes": frappe.as_json(
							{"send_to_recipient": "1", "recipient_message": "missing email"}
						),
					}
				],
			}
		)
		with self.assertRaises(frappe.ValidationError):
			cart.insert(ignore_permissions=True)

	def test_a_send_date_that_passed_never_blocks_a_placed_order_or_other_cart_edits(self):
		from frappe.utils.data import add_days, today

		from commera.gift_cards.fulfillment import fulfill_order_gift_cards

		gc_item = self.make_gift_card_item(amount=50.0)
		late = {
			"send_to_recipient": "1",
			"recipient_email": "late-friend@example.com",
			"send_on": str(add_days(today(), -2)),
		}

		# The payment settled after the send date: the order is placed and the gift goes out now.
		order = self.make_paid_gift_card_order(gc_item, attributes=late)
		frappe.db.after_commit.reset()
		issued = fulfill_order_gift_cards(order.name)
		self.assertEqual(len(issued), 1)
		status, scheduled_at = frappe.db.get_value(
			"Commera Gift Card", issued[0], ["status", "scheduled_send_at"]
		)
		self.assertEqual((status, scheduled_at), ("Active", None))

		# In a cart, the date is checked on a new or edited line only.
		cart = frappe.get_doc(
			{
				"doctype": "Commera Cart",
				"cart_key": f"gc-cart-{frappe.generate_hash(length=10)}",
				"lines": [
					{
						"item_code": gc_item,
						"qty": 1,
						"attributes": frappe.as_json({**late, "send_on": str(add_days(today(), 2))}),
					}
				],
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			"Commera Cart Line", cart.lines[0].name, "attributes", frappe.as_json(late, indent=None)
		)
		cart.reload()
		cart.lines[0].qty = 2
		cart.save(ignore_permissions=True)
		self.assertEqual(cart.reload().lines[0].qty, 2)

		cart.add_lines([{"item_code": gc_item, "attributes": {**late, "recipient_name": "Second"}}])
		with self.assertRaisesRegex(frappe.ValidationError, "Send date cannot be in the past"):
			cart.save(ignore_permissions=True)
		cart.reload()
		cart.lines[0].attributes = frappe.as_json({**late, "recipient_name": "Edited"})
		with self.assertRaisesRegex(frappe.ValidationError, "Send date cannot be in the past"):
			cart.save(ignore_permissions=True)

	def test_a_scheduled_gift_expires_counting_from_its_send_date(self):
		from frappe.utils.data import add_days, getdate, today

		from commera.gift_cards.fulfillment import fulfill_order_gift_cards

		gc_item = self.make_gift_card_item(amount=50.0, expiry_days=30)
		gift = {"send_to_recipient": "1", "recipient_email": "later@example.com"}
		for send_on, expected_status, expected_days in (
			(str(add_days(today(), 60)), "Scheduled", 90),
			(None, "Active", 30),
		):
			with self.subTest(send_on=send_on):
				attributes = {**gift, "send_on": send_on} if send_on else gift
				order = self.make_paid_gift_card_order(gc_item, attributes=attributes)
				frappe.db.after_commit.reset()
				card = frappe.get_doc("Commera Gift Card", fulfill_order_gift_cards(order.name)[0])
				self.assertEqual(card.status, expected_status)
				self.assertEqual(getdate(card.expires_on), getdate(add_days(today(), expected_days)))

	def test_fulfillment_reads_the_order_under_its_lock(self):
		from unittest.mock import call, patch

		from commera.gift_cards.fulfillment import fulfill_order_gift_cards

		order = self.make_paid_gift_card_order(self.make_gift_card_item(amount=50.0))
		frappe.db.after_commit.reset()
		with patch("commera.gift_cards.fulfillment.frappe.get_doc", wraps=frappe.get_doc) as get_doc:
			self.assertEqual(len(fulfill_order_gift_cards(order.name)), 1)
		self.assertIn(call("Sales Order", order.name, for_update=True), get_doc.call_args_list)
		self.assertEqual(fulfill_order_gift_cards("ZZ-NO-SUCH-ORDER"), [])

	def test_multi_unit_issuance_is_idempotent_and_emails_self_and_immediate_recipient(self):
		from frappe.utils.data import add_days, getdate, today

		from commera.emails.notifications import seed_customer_emails
		from commera.gift_cards.codes import get_gift_card_secret_code
		from commera.gift_cards.fulfillment import fulfill_order_gift_cards

		seed_customer_emails()
		gc_item = self.make_gift_card_item(amount=75.0, expiry_days=180, suffix="festive")

		# 1. Self-purchase with qty = 3 -> 3 distinct Active cards, re-run stays at 3, order -> Fulfilled.
		self_order = self.make_paid_gift_card_order(gc_item, qty=3, buyer_email="self-buyer@example.com")
		frappe.db.after_commit.reset()
		first_run = fulfill_order_gift_cards(self_order.name)
		frappe.db.after_commit.run()
		second_run = fulfill_order_gift_cards(self_order.name)
		frappe.db.after_commit.run()

		self.assertEqual(len(first_run), 3)
		self.assertEqual(second_run, [])

		cards = frappe.get_all(
			"Commera Gift Card",
			filters={"sales_order": self_order.name},
			fields=[
				"name",
				"status",
				"source",
				"initial_value",
				"balance",
				"unit_index",
				"expires_on",
				"template_suffix",
				"public_token",
				"notification_sent_at",
				"issue_journal_entry",
			],
			order_by="unit_index asc",
		)
		self.assertEqual(len(cards), 3)
		self.assertEqual([card.unit_index for card in cards], [1, 2, 3])
		self.assertEqual(len({card.public_token for card in cards}), 3)
		codes = {get_gift_card_secret_code(card.name) for card in cards}
		self.assertEqual(len(codes), 3)

		expected_expiry = getdate(add_days(today(), 180))
		for card in cards:
			self.assertEqual(card.status, "Active")
			self.assertEqual(card.source, "Purchased")
			self.assertEqual(flt(card.initial_value), 75.0)
			self.assertEqual(flt(card.balance), 75.0)
			self.assertEqual(getdate(card.expires_on), expected_expiry)
			self.assertEqual(card.template_suffix, "festive")
			self.assertIsNone(card.issue_journal_entry)
			self.assertIsNotNone(card.notification_sent_at)

		self.assertEqual(
			frappe.db.get_value("Sales Order", self_order.name, "custom_ecommerce_status"),
			"Fulfilled",
		)

		queued_self = self.get_queued_emails_for_cards([card.name for card in cards])
		self.assertEqual(len(queued_self), 3)
		for email_row, card in zip(queued_self, cards, strict=True):
			self.assertEqual(email_row["recipients"], ["self-buyer@example.com"])
			self.assertIn(get_gift_card_secret_code(card.name), email_row["html"])
			self.assertIn(f"/gift-cards/{card.public_token}", email_row["html"])
			self.assertIn('dir="ltr"', email_row["html"])

		# 2. Immediate recipient gift (send_on unset): Active card + gift_card_received + gift_card_buyer_receipt.
		gift_order = self.make_paid_gift_card_order(
			gc_item,
			qty=1,
			buyer_email="giver@example.com",
			attributes={
				"send_to_recipient": "1",
				"recipient_email": "receiver@example.com",
				"recipient_name": "Nadia",
				"recipient_message": "Enjoy your gift!",
			},
		)
		frappe.db.after_commit.reset()
		issued_gift = fulfill_order_gift_cards(gift_order.name)
		frappe.db.after_commit.run()
		self.assertEqual(len(issued_gift), 1)
		gift_card = frappe.get_doc("Commera Gift Card", issued_gift[0])
		self.assertEqual(gift_card.status, "Active")
		self.assertIsNotNone(gift_card.notification_sent_at)

		queued_gift = self.get_queued_emails_for_cards([gift_card.name])
		self.assertEqual(len(queued_gift), 2)
		self.assertEqual(
			[row["recipients"][0] for row in queued_gift], ["receiver@example.com", "giver@example.com"]
		)
		by_recipient = {row["recipients"][0]: row for row in queued_gift}
		self.assertIn("Enjoy your gift!", by_recipient["receiver@example.com"]["html"])
		self.assertIn(get_gift_card_secret_code(gift_card.name), by_recipient["receiver@example.com"]["html"])
		buyer_html = by_recipient["giver@example.com"]["html"]
		self.assertIn("receiver@example.com", buyer_html)
		self.assertIn("Your gift card for Nadia is on its way.", buyer_html)
		self.assertIn(">Sending shortly</p>", buyer_html)
		self.assertNotIn("has been sent", buyer_html)
		self.assertNotIn(">Sent</p>", buyer_html)
		self.assertNotIn(f"/gift-cards/{gift_card.public_token}", buyer_html)
		self.assertNotIn(get_gift_card_secret_code(gift_card.name), buyer_html)
		self.assertIn("/account/orders/detail?order_id=", buyer_html)
		self.assertIn("View order", buyer_html)
		self.assertIn("Gift card ending in", buyer_html)
		self.assertIn(gift_card.last_characters, buyer_html)

		# Delivery status reflects real Email Queue disposition: Not Sent/Sending -> queued, Error -> failed, Sent -> sent.
		from commera.gift_cards.emails import (
			DELIVERY_STATUS_FAILED,
			DELIVERY_STATUS_QUEUED,
			DELIVERY_STATUS_SENT,
			EMAIL_RECEIVED,
			build_canonical_message_id,
			get_card_delivery_status,
		)

		self.assertEqual(get_card_delivery_status(gift_card), DELIVERY_STATUS_QUEUED)
		queue_name = frappe.db.get_value(
			"Email Queue", {"message_id": build_canonical_message_id(EMAIL_RECEIVED, gift_card.name)}, "name"
		)
		self.assertTrue(queue_name)
		frappe.db.set_value("Email Queue", queue_name, "status", "Sending")
		self.assertEqual(get_card_delivery_status(gift_card), DELIVERY_STATUS_QUEUED)
		frappe.db.set_value("Email Queue", queue_name, "status", "Error")
		self.assertEqual(get_card_delivery_status(gift_card), DELIVERY_STATUS_FAILED)
		frappe.db.set_value("Email Queue", queue_name, "status", "Partially Errored")
		self.assertEqual(get_card_delivery_status(gift_card), DELIVERY_STATUS_FAILED)
		frappe.db.set_value("Email Queue", queue_name, "status", "Cancelled")
		from commera.gift_cards.emails import DELIVERY_STATUS_CREATED

		self.assertEqual(get_card_delivery_status(gift_card), DELIVERY_STATUS_CREATED)
		frappe.db.set_value("Email Queue", queue_name, "status", "Sent")
		self.assertEqual(get_card_delivery_status(gift_card), DELIVERY_STATUS_SENT)

	def test_buyer_receipt_reports_ready_when_recipient_email_disabled(self):
		from commera.emails.notifications import get_customer_email_setting, seed_customer_emails
		from commera.gift_cards.emails import EMAIL_RECEIVED, deliver_card_code
		from commera.gift_cards.fulfillment import fulfill_order_gift_cards

		seed_customer_emails()
		received_row = get_customer_email_setting(EMAIL_RECEIVED)
		frappe.db.set_value("Commera Email", received_row.name, "enabled", 0)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		self.addCleanup(frappe.db.set_value, "Commera Email", received_row.name, "enabled", 1)

		gc_item = self.make_gift_card_item(amount=65.0)
		gift_order = self.make_paid_gift_card_order(
			gc_item,
			qty=1,
			buyer_email="giver-disabled@example.com",
			attributes={
				"send_to_recipient": "1",
				"recipient_email": "receiver-disabled@example.com",
				"recipient_name": "Tariq",
			},
		)
		frappe.db.after_commit.reset()
		issued = fulfill_order_gift_cards(gift_order.name)
		frappe.db.after_commit.run()
		self.assertEqual(len(issued), 1)

		gift_card = frappe.get_doc("Commera Gift Card", issued[0])
		self.assertIsNone(gift_card.notification_sent_at)
		self.assertFalse(
			deliver_card_code(
				gift_card,
				recipient=gift_card.recipient_email,
				email_key=EMAIL_RECEIVED,
			)
		)

		queued = self.get_queued_emails_for_cards([gift_card.name])
		self.assertEqual(len(queued), 1)
		self.assertEqual(queued[0]["recipients"], ["giver-disabled@example.com"])
		buyer_html = queued[0]["html"]
		self.assertIn("Your gift card for Tariq is ready.", buyer_html)
		self.assertIn(">Ready</p>", buyer_html)
		self.assertNotIn("has been sent", buyer_html)
		self.assertNotIn(">Sent</p>", buyer_html)

	def test_scheduled_recipient_delivery_uses_buyer_timezone_and_15_min_cron_activates_due_cards(self):
		from datetime import datetime, timedelta

		from frappe.utils.data import add_days, get_datetime, getdate, today

		from commera.emails.notifications import seed_customer_emails
		from commera.gift_cards.codes import get_gift_card_secret_code
		from commera.gift_cards.fulfillment import fulfill_order_gift_cards
		from commera.gift_cards.ledger import activate_scheduled_gift_cards

		seed_customer_emails()
		gc_item = self.make_gift_card_item(amount=120.0)
		send_date = getdate(add_days(today(), 5))
		# Riyadh UTC+3 -> JS getTimezoneOffset() == -180; 07:00 local == 04:00 UTC.
		expected_utc = datetime(send_date.year, send_date.month, send_date.day, 4, 0, 0)

		scheduled_order = self.make_paid_gift_card_order(
			gc_item,
			qty=1,
			buyer_email="planner@example.com",
			attributes={
				"send_to_recipient": "1",
				"recipient_email": "future-friend@example.com",
				"recipient_name": "Omar",
				"recipient_message": "Happy Eid!",
				"send_on": str(send_date),
				"timezone_offset": "-180",
			},
		)
		frappe.db.after_commit.reset()
		issued = fulfill_order_gift_cards(scheduled_order.name)
		frappe.db.after_commit.run()
		self.assertEqual(len(issued), 1)

		card = frappe.get_doc("Commera Gift Card", issued[0])
		self.assertEqual(card.status, "Scheduled")
		self.assertEqual(get_datetime(card.scheduled_send_at), expected_utc)
		self.assertIsNone(card.notification_sent_at)

		# Buyer receipt sent immediately; recipient email NOT sent yet!
		queued_before = self.get_queued_emails_for_cards([card.name])
		self.assertEqual(len(queued_before), 1)
		self.assertEqual(queued_before[0]["recipients"], ["planner@example.com"])
		self.assertIn("future-friend@example.com", queued_before[0]["html"])

		# Running cron before scheduled_send_at leaves card Scheduled.
		activated_early = activate_scheduled_gift_cards(as_of=expected_utc - timedelta(minutes=15))
		self.assertNotIn(card.name, activated_early)
		card.reload()
		self.assertEqual(card.status, "Scheduled")
		self.assertIsNone(card.notification_sent_at)

		# Running cron at scheduled_send_at activates card and sends gift_card_received once.
		activated_due = activate_scheduled_gift_cards(as_of=expected_utc)
		self.assertIn(card.name, activated_due)
		card.reload()
		self.assertEqual(card.status, "Active")
		self.assertIsNotNone(card.notification_sent_at)

		queued_after = self.get_queued_emails_for_cards([card.name])
		self.assertEqual(len(queued_after), 2)
		recipient_email = next(
			row for row in queued_after if row["recipients"] == ["future-friend@example.com"]
		)
		self.assertIn("Happy Eid!", recipient_email["html"])
		self.assertIn(get_gift_card_secret_code(card.name), recipient_email["html"])
		self.assertIn(f"/gift-cards/{card.public_token}", recipient_email["html"])

		# Re-running cron is idempotent.
		self.assertEqual(activate_scheduled_gift_cards(as_of=expected_utc + timedelta(minutes=15)), [])
		self.assertEqual(len(self.get_queued_emails_for_cards([card.name])), 2)

	def test_partial_settled_invoice_does_not_mark_gift_card_order_paid(self):
		from commera.checkout.quotation import new_cart_quotation
		from commera.gift_cards.fulfillment import fulfill_order_gift_cards, is_order_paid_for_gift_cards
		from commera.orders.invoicing import create_payment_entry
		from commera.platform.compat import _make_sales_order, make_sales_invoice
		from commera.tests.test_admin_customers import make_customer
		from commera.tests.test_admin_orders import ensure_fiscal_year

		ensure_fiscal_year()
		settings = frappe.get_cached_doc("Commera Settings")
		physical_item = f"ZZ-PART-{frappe.generate_hash(length=8)}"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": physical_item,
				"item_name": physical_item,
				"item_group": frappe.get_all("Item Group", {"is_group": 0}, pluck="name", limit=1)[0],
				"stock_uom": "Nos",
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": physical_item,
				"price_list": settings.default_price_list,
				"price_list_rate": 50.0,
				"selling": 1,
			}
		).insert(ignore_permissions=True)
		gc_item = self.make_gift_card_item(amount=100.0)
		customer = frappe.get_doc("Customer", make_customer())
		quotation = new_cart_quotation(customer, "partial-pay@example.com", None)
		quotation.selling_price_list = settings.default_price_list
		quotation.append(
			"items",
			{
				"item_code": physical_item,
				"qty": 1,
				"rate": 50.0,
				"warehouse": settings.ecommerce_warehouse,
			},
		)
		quotation.append(
			"items",
			{
				"item_code": gc_item,
				"qty": 1,
				"warehouse": settings.ecommerce_warehouse,
			},
		)
		quotation.insert(ignore_permissions=True)
		quotation.submit()

		sales_order = _make_sales_order(quotation.name, ignore_permissions=True)
		sales_order.delivery_date = sales_order.transaction_date
		sales_order.contact_email = "partial-pay@example.com"
		sales_order.insert(ignore_permissions=True)
		sales_order.submit()

		partial_invoice = make_sales_invoice(sales_order.name, ignore_permissions=True)
		partial_invoice.items = [row for row in partial_invoice.items if row.item_code == physical_item]
		partial_invoice.flags.ignore_permissions = True
		partial_invoice.insert()
		partial_invoice.submit()
		create_payment_entry(
			partial_invoice, "Cash", flt(partial_invoice.grand_total), f"PART-{sales_order.name}"
		)
		partial_invoice.reload()
		self.assertEqual(flt(partial_invoice.outstanding_amount, 2), 0.0)

		sales_order.reload()
		self.assertFalse(is_order_paid_for_gift_cards(sales_order))
		self.assertEqual(fulfill_order_gift_cards(sales_order.name), [])
		self.assertFalse(frappe.db.exists("Commera Gift Card", {"sales_order": sales_order.name}))

		remaining_invoice = make_sales_invoice(sales_order.name, ignore_permissions=True)
		remaining_invoice.flags.ignore_permissions = True
		remaining_invoice.insert()
		remaining_invoice.submit()
		create_payment_entry(
			remaining_invoice, "Cash", flt(remaining_invoice.grand_total), f"REST-{sales_order.name}"
		)
		sales_order.reload()
		self.assertTrue(is_order_paid_for_gift_cards(sales_order))
		self.assertEqual(len(fulfill_order_gift_cards(sales_order.name)), 1)


class TestGiftCardEmailsAndResend(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		self.admin_user = make_staff_user(COMMERA_ADMIN)
		self.basic_staff = make_staff_user(COMMERA_USER)

	def get_queued_emails_for_card(self, card_name: str) -> list[dict]:
		from email import message_from_string
		from email.header import decode_header, make_header

		queued = []
		for row in frappe.get_all(
			"Email Queue",
			filters={"reference_doctype": "Commera Gift Card", "reference_name": card_name},
			fields=["name", "message"],
			order_by="creation asc, name asc",
		):
			mime = message_from_string(row.message)
			html = next(
				part.get_payload(decode=True).decode()
				for part in mime.walk()
				if part.get_content_type() == "text/html"
			)
			queued.append(
				{
					"recipients": frappe.get_all(
						"Email Queue Recipient", filters={"parent": row.name}, pluck="recipient"
					),
					"subject": str(make_header(decode_header(mime["Subject"]))),
					"html": html,
				}
			)
		return queued

	def test_customer_emails_seed_preview_and_render_rtl_arabic_cleanly(self):
		from frappe.translate import print_language

		from commera.api.admin.customer_emails import get_email_preview
		from commera.emails.notifications import render_customer_email, seed_customer_emails
		from commera.gift_cards.emails import (
			EMAIL_BUYER_RECEIPT,
			EMAIL_ISSUED,
			EMAIL_RECEIVED,
			get_sample_gift_card_email_args,
		)

		seed_customer_emails()
		settings = frappe.get_doc("Commera Settings")
		seeded_keys = {row.email for row in settings.customer_emails}
		for key in (EMAIL_ISSUED, EMAIL_RECEIVED, EMAIL_BUYER_RECEIPT):
			self.assertIn(key, seeded_keys)
			preview = get_email_preview(key)
			self.assertFalse(preview["needs_order"])
			self.assertTrue(preview["subject"])
			self.assertIn('dir="ltr"', preview["html"])
			if key == EMAIL_BUYER_RECEIPT:
				self.assertNotIn("/gift-cards/", preview["html"])
				self.assertNotIn("7K9P-M4XQ-R8WT-3V2N", preview["html"])
				self.assertIn("/account/orders/detail?order_id=ORD-00001", preview["html"])
				self.assertIn("View order", preview["html"])
				self.assertNotIn("View gift card", preview["html"])
			else:
				self.assertIn("/gift-cards/sample-gift-card-token", preview["html"])
				self.assertIn("7K9P-M4XQ-R8WT-3V2N", preview["html"])

		# Arabic RTL rendering preserves dir="rtl" on <html> and dir="ltr" on the code box.
		with print_language("ar"):
			for key in (EMAIL_ISSUED, EMAIL_RECEIVED, EMAIL_BUYER_RECEIPT):
				args = {**get_sample_gift_card_email_args(key), "language": "ar"}
				rendered = render_customer_email(key, args)
				self.assertIn('dir="rtl"', rendered["html"])
				self.assertIn('lang="ar"', rendered["html"])
				self.assertIn('dir="ltr"', rendered["html"])
				self.assertIn("بطاقة الهدية", rendered["html"])

	def test_resend_notification_admin_api_enforces_permissions_and_targets(self):
		from datetime import datetime

		from frappe.utils.data import add_days, getdate, today

		from commera.api.admin.gift_cards import disable_gift_card, resend_notification
		from commera.emails.notifications import seed_customer_emails
		from commera.gift_cards.codes import get_gift_card_secret_code
		from commera.gift_cards.ledger import issue as issue_gift_card

		seed_customer_emails()
		frappe.set_user(self.admin_user)

		# Active recipient card.
		active_result = issue_gift_card(
			90.0,
			source="Manual",
			purchaser_email="buyer-resend@example.com",
			send_to_recipient=1,
			recipient_name="Layla",
			recipient_email="layla@example.com",
			recipient_message="Thank you!",
			post_gl=0,
		)
		active_card_name = active_result["gift_card"]["name"]
		active_code = active_result["code"]

		# Non-admin denied.
		frappe.set_user(self.basic_staff)
		with self.assertRaises(frappe.PermissionError):
			resend_notification(active_card_name, target="recipient")

		frappe.set_user(self.admin_user)
		with self.assertRaises(frappe.ValidationError):
			resend_notification(active_card_name, target="invalid")

		# Resend to recipient queues gift_card_received with full code.
		recipient_res = resend_notification(active_card_name, target="recipient")
		self.assertEqual(recipient_res["email"], "gift_card_received")
		self.assertEqual(recipient_res["recipient"], "layla@example.com")

		# Resend to customer queues gift_card_buyer_receipt without leaking full code.
		customer_res = resend_notification(active_card_name, target="customer")
		self.assertEqual(customer_res["email"], "gift_card_buyer_receipt")
		self.assertEqual(customer_res["recipient"], "buyer-resend@example.com")

		queued = self.get_queued_emails_for_card(active_card_name)
		self.assertEqual(len(queued), 2)
		self.assertEqual(queued[0]["recipients"], ["layla@example.com"])
		self.assertIn(active_code, queued[0]["html"])
		active_public_token = frappe.db.get_value("Commera Gift Card", active_card_name, "public_token")
		self.assertEqual(queued[1]["recipients"], ["buyer-resend@example.com"])
		self.assertNotIn(active_code, queued[1]["html"])
		self.assertNotIn(f"/gift-cards/{active_public_token}", queued[1]["html"])
		self.assertNotIn("/gift-cards/", queued[1]["html"])
		self.assertNotIn("View gift card", queued[1]["html"])
		self.assertNotIn("View order", queued[1]["html"])

		# Scheduled card rejects recipient resend but allows customer receipt resend.
		future_date = getdate(add_days(today(), 14))
		scheduled_result = issue_gift_card(
			60.0,
			source="Manual",
			purchaser_email="sched-buyer@example.com",
			send_to_recipient=1,
			recipient_email="sched-recipient@example.com",
			send_on=str(future_date),
			scheduled_send_at=datetime(future_date.year, future_date.month, future_date.day, 7, 0, 0),
			post_gl=0,
		)
		scheduled_name = scheduled_result["gift_card"]["name"]
		with self.assertRaises(frappe.ValidationError):
			resend_notification(scheduled_name, target="recipient")
		sched_customer_res = resend_notification(scheduled_name, target="customer")
		self.assertEqual(sched_customer_res["email"], "gift_card_buyer_receipt")

		# Self-purchase card resends gift_card_issued to customer with full code.
		self_result = issue_gift_card(
			45.0,
			source="Manual",
			purchaser_email="self-resend@example.com",
			post_gl=0,
		)
		self_name = self_result["gift_card"]["name"]
		self_res = resend_notification(self_name, target="customer")
		self.assertEqual(self_res["email"], "gift_card_issued")
		self_queued = self.get_queued_emails_for_card(self_name)
		self.assertEqual(len(self_queued), 1)
		self.assertIn(get_gift_card_secret_code(self_name), self_queued[0]["html"])

		# Disabled card blocks resend.
		disable_gift_card(self_name, reason="Fraud check")
		with self.assertRaises(frappe.ValidationError):
			resend_notification(self_name, target="customer")

	def test_resend_notification_throws_when_outgoing_email_is_not_configured(self):
		from unittest.mock import patch

		from commera.api.admin.gift_cards import resend_notification
		from commera.emails.notifications import seed_customer_emails
		from commera.gift_cards.ledger import issue as issue_gift_card

		seed_customer_emails()
		frappe.set_user(self.admin_user)

		recipient_card_name = issue_gift_card(
			90.0,
			source="Manual",
			purchaser_email="buyer-no-smtp@example.com",
			send_to_recipient=1,
			recipient_name="Layla",
			recipient_email="layla-no-smtp@example.com",
			post_gl=0,
		)["gift_card"]["name"]
		self_card_name = issue_gift_card(
			50.0,
			source="Manual",
			purchaser_email="self-no-smtp@example.com",
			post_gl=0,
		)["gift_card"]["name"]

		frappe.flags.mute_emails = False
		with patch("commera.gift_cards.emails.EmailAccount.find_outgoing", return_value=None):
			with self.assertRaisesRegex(
				frappe.ValidationError,
				"Outgoing email is not configured. Configure an outgoing email account to send gift card emails.",
			):
				resend_notification(recipient_card_name, target="recipient")
			with self.assertRaisesRegex(
				frappe.ValidationError,
				"Outgoing email is not configured. Configure an outgoing email account to send gift card emails.",
			):
				resend_notification(recipient_card_name, target="customer")
			with self.assertRaisesRegex(
				frappe.ValidationError,
				"Outgoing email is not configured. Configure an outgoing email account to send gift card emails.",
			):
				resend_notification(self_card_name, target="customer")

		self.assertIsNone(
			frappe.db.get_value("Commera Gift Card", recipient_card_name, "notification_sent_at")
		)
		self.assertIsNone(frappe.db.get_value("Commera Gift Card", self_card_name, "notification_sent_at"))
		self.assertEqual(self.get_queued_emails_for_card(recipient_card_name), [])
		self.assertEqual(self.get_queued_emails_for_card(self_card_name), [])

	def test_buyer_receipt_never_exposes_card_url_or_plaintext_code(self):
		from commera.emails.notifications import render_customer_email, seed_customer_emails
		from commera.gift_cards.emails import (
			EMAIL_BUYER_RECEIPT,
			_send_gift_card_email,
			get_sample_gift_card_email_args,
		)
		from commera.gift_cards.ledger import issue as issue_gift_card

		seed_customer_emails()

		# Sample context omits card URL and plaintext code completely.
		sample = get_sample_gift_card_email_args(EMAIL_BUYER_RECEIPT)
		self.assertNotIn("url", sample["gift_card"])
		self.assertNotIn("card_url", sample)
		self.assertNotIn("card_url", sample["gift_card"])
		self.assertIsNone(sample["gift_card"]["code"])
		self.assertTrue(sample["order_url"])

		sample_html = render_customer_email(EMAIL_BUYER_RECEIPT, {**sample, "language": "en"})["html"]
		self.assertNotIn("/gift-cards/", sample_html)
		self.assertNotIn("7K9P-M4XQ-R8WT-3V2N", sample_html)
		self.assertIn("View order", sample_html)
		self.assertIn("Gift card ending in", sample_html)
		self.assertIn("3V2N", sample_html)
		self.assertIn("Sends on", sample_html)
		self.assertIn("Your gift card for Sam is scheduled for", sample_html)
		value_cell = sample_html.split("Gift card value", 1)[1].split("</td>", 1)[0]
		self.assertIn('<span dir="ltr" style="unicode-bidi:isolate">', value_cell)
		self.assertIn("Gift card ending in", value_cell)
		self.assertIn("3V2N", value_cell)

		# Even if a caller passes include_secret_code=True, buyer receipt strips code and token URL.
		frappe.set_user(self.admin_user)
		issued = issue_gift_card(
			80.0,
			source="Manual",
			purchaser_email="buyer-safe@example.com",
			send_to_recipient=1,
			recipient_name="Mona",
			recipient_email="mona@example.com",
			recipient_message="Enjoy!",
			post_gl=0,
		)
		card = frappe.get_doc("Commera Gift Card", issued["gift_card"]["name"])
		_send_gift_card_email(
			EMAIL_BUYER_RECEIPT,
			card,
			"buyer-safe@example.com",
			include_secret_code=True,
			force=True,
		)
		[queued_ready] = self.get_queued_emails_for_card(card.name)
		self.assertNotIn(issued["code"], queued_ready["html"])
		self.assertNotIn(card.public_token, queued_ready["html"])
		self.assertNotIn("/gift-cards/", queued_ready["html"])
		self.assertIn("Your gift card for Mona is ready.", queued_ready["html"])
		self.assertIn("Delivery", queued_ready["html"])
		self.assertIn(">Ready</p>", queued_ready["html"])
		self.assertNotIn("has been sent", queued_ready["html"])
		self.assertIn("Gift card ending in", queued_ready["html"])
		self.assertIn(card.last_characters, queued_ready["html"])
		self.assertNotIn("View order", queued_ready["html"])
		self.assertNotIn("View gift card", queued_ready["html"])

		# Once recipient notification is recorded, buyer receipt truthfully reports sent.
		from frappe.utils import now_datetime

		card.db_set("notification_sent_at", now_datetime(), update_modified=False)
		card.reload()
		_send_gift_card_email(
			EMAIL_BUYER_RECEIPT,
			card,
			"buyer-safe@example.com",
			include_secret_code=True,
			force=True,
		)
		queued_sent = self.get_queued_emails_for_card(card.name)[-1]
		self.assertIn("Your gift card has been sent to Mona.", queued_sent["html"])
		self.assertIn(">Sent</p>", queued_sent["html"])
		self.assertNotIn(issued["code"], queued_sent["html"])
		self.assertNotIn("/gift-cards/", queued_sent["html"])

	def test_gift_card_emails_render_hero_value_monospace_code_quote_bar_and_brand_consistency(self):
		from frappe.translate import print_language

		from commera.emails.notifications import render_customer_email, seed_customer_emails
		from commera.gift_cards.emails import (
			EMAIL_BUYER_RECEIPT,
			EMAIL_ISSUED,
			EMAIL_RECEIVED,
			format_email_money,
			get_sample_gift_card_email_args,
		)

		seed_customer_emails()

		# Storefront-aligned money formatting: no stray space after symbol, ISO code for riyal/dirham.
		self.assertEqual(format_email_money(100.0, "INR", "en"), "₹100.00")
		self.assertEqual(format_email_money(100.0, "USD", "en"), "$100.00")
		self.assertEqual(format_email_money(100.0, "SAR", "en"), "SAR\u00a0100.00")

		for key, expected_heading in (
			(EMAIL_RECEIVED, "Sam, you received a gift card"),
			(EMAIL_ISSUED, "Alex, your gift card is ready"),
		):
			with self.subTest(email=key):
				args = {**get_sample_gift_card_email_args(key), "language": "en"}
				args["brand"] = {
					**args["brand"],
					"name": "Commera",
					"legal_name": "Lifestyle Demo",
					"address": "",
					"tax_id": None,
				}
				args["gift_card"] = {
					**args["gift_card"],
					"currency": "INR",
					"initial_value_display": format_email_money(100.0, "INR", "en"),
				}
				html = render_customer_email(key, args)["html"]

				# Heading has no trailing period and includes responsive mobile heading class.
				self.assertIn('class="email-heading"', html)
				self.assertIn(
					".email-heading { font-size: 22px !important; line-height: 1.2 !important; }", html
				)
				self.assertIn(f">{expected_heading}</p>", html)
				self.assertNotIn(f">{expected_heading}.</p>", html)
				# Bold 32px hero value isolated LTR with no stray currency space and non-breaking expiry date.
				self.assertIn("font-size:32px", html)
				self.assertIn("font-weight:700", html)
				self.assertIn("letter-spacing:-0.02em", html)
				self.assertIn("font-variant-numeric:tabular-nums", html)
				self.assertIn('<span dir="ltr" style="unicode-bidi:isolate">₹100.00</span>', html)
				self.assertNotIn("₹ 100.00", html)
				self.assertIn("Expires ", html)
				self.assertIn("\u00a0", args["gift_card"]["expires_on_display"])
				# Monospace single-line code box with responsive mobile rule.
				self.assertIn("ui-monospace", html)
				self.assertIn("font-size:18px", html)
				self.assertIn("letter-spacing:0.05em", html)
				self.assertIn("white-space:nowrap", html)
				self.assertIn("word-break:normal", html)
				self.assertNotIn("<wbr>", html)
				self.assertIn("padding:18px 12px", html)
				self.assertIn("@media only screen and (max-width: 420px)", html)
				self.assertIn("font-size: 15px !important", html)
				self.assertIn("7K9P-M4XQ-R8WT-3V2N", html)
				# Tap-friendly full-width CTA button.
				self.assertIn("padding:14px 24px", html)
				self.assertIn("display:block;width:100%;text-align:center;box-sizing:border-box", html)
				# Every email footer names the legal entity, not the store's display name.
				self.assertIn("Lifestyle Demo.<br>", html)
				self.assertNotIn("Commera.<br>", html)

		address_args = {**get_sample_gift_card_email_args(EMAIL_ISSUED), "language": "en"}
		address_args["brand"] = {
			**address_args["brand"],
			"name": "Commera",
			"legal_name": "Lifestyle Demo",
			"address": "123 Market St",
			"tax_id": "TAX-99",
		}
		address_html = render_customer_email(EMAIL_ISSUED, address_args)["html"]
		self.assertIn("Lifestyle Demo, 123 Market St. TAX-99.<br>", address_html)

		# Long 32-char custom code wraps cleanly at hyphen boundaries instead of overflowing with nowrap.
		long_code_args = {**get_sample_gift_card_email_args(EMAIL_ISSUED), "language": "en"}
		long_code_args["gift_card"] = {
			**long_code_args["gift_card"],
			"code": "SUMMER-VIP-2026-CUSTOM-GIFT-CARD",
		}
		long_code_html = render_customer_email(EMAIL_ISSUED, long_code_args)["html"]
		self.assertIn("white-space:normal", long_code_html)
		self.assertIn("overflow-wrap:anywhere", long_code_html)
		self.assertIn("word-break:break-word", long_code_html)
		self.assertIn("font-size:16px", long_code_html)
		self.assertIn("letter-spacing:0.03em", long_code_html)
		self.assertNotIn("white-space:nowrap", long_code_html)
		self.assertIn("SUMMER-<wbr>VIP-<wbr>2026-<wbr>CUSTOM-<wbr>GIFT-<wbr>CARD", long_code_html)

		# Received email renders editorial quote bar, multiline/bidi note, contrast, and usage note.
		received_args = {**get_sample_gift_card_email_args(EMAIL_RECEIVED), "language": "en"}
		received_args["gift_card"] = {
			**received_args["gift_card"],
			"recipient_message": "Happy birthday!\nEnjoy shopping.",
		}
		received_html = render_customer_email(EMAIL_RECEIVED, received_args)["html"]
		self.assertIn("border-left:3px solid #171717", received_html)
		self.assertIn("white-space:pre-line", received_html)
		self.assertIn('<bdi dir="auto">Happy birthday!\nEnjoy shopping.</bdi>', received_html)
		self.assertIn("— Alex", received_html)
		self.assertIn("Enter this code at checkout.", received_html)
		self.assertIn("margin-right:10px", received_html)
		self.assertIn("color:#595959", received_html)

		# Queued buyer receipt sample renders human queue copy and WCAG AA metadata contrast.
		queued_receipt_args = {
			**get_sample_gift_card_email_args(EMAIL_BUYER_RECEIPT, delivery_status="queued"),
			"language": "en",
		}
		queued_receipt_html = render_customer_email(EMAIL_BUYER_RECEIPT, queued_receipt_args)["html"]
		self.assertIn("Your gift card for Sam is on its way.", queued_receipt_html)
		self.assertIn(">Sending shortly</p>", queued_receipt_html)
		self.assertIn("color:#595959", queued_receipt_html)

		# Failed buyer receipt sample renders explicit failure guidance and support link when configured.
		failed_receipt_args = {
			**get_sample_gift_card_email_args(
				EMAIL_BUYER_RECEIPT, delivery_status="failed", support_email="support@commera.demo"
			),
			"language": "en",
		}
		failed_receipt_html = render_customer_email(EMAIL_BUYER_RECEIPT, failed_receipt_args)["html"]
		self.assertIn(
			"We couldn&#39;t deliver your gift card to Sam yet. Please contact",
			failed_receipt_html,
		)
		self.assertIn("at support@commera.demo for help.", failed_receipt_html)
		self.assertIn('class="email-cta" href="mailto:support@commera.demo"', failed_receipt_html)
		self.assertIn(">Contact support</span></a>", failed_receipt_html)
		self.assertIn(">View order</a>", failed_receipt_html)
		self.assertLess(failed_receipt_html.index("Contact support"), failed_receipt_html.index("View order"))
		self.assertIn(">Delivery failed</p>", failed_receipt_html)
		self.assertNotIn(">Ready</p>", failed_receipt_html)

		# Resend-failed buyer receipt distinguishes prior confirmed delivery from a failed resend.
		resend_failed_args = {
			**get_sample_gift_card_email_args(
				EMAIL_BUYER_RECEIPT, delivery_status="resend_failed", support_email="support@commera.demo"
			),
			"language": "en",
		}
		resend_failed_html = render_customer_email(EMAIL_BUYER_RECEIPT, resend_failed_args)["html"]
		self.assertIn(
			"Your gift card was already sent to Sam, but the latest resend couldn&#39;t be delivered.",
			resend_failed_html,
		)
		self.assertIn(">Resend failed</p>", resend_failed_html)
		self.assertIn('class="email-cta" href="mailto:support@commera.demo"', resend_failed_html)
		self.assertIn(">View order</a>", resend_failed_html)

		# Without a configured support email, failed receipt omits mailto CTA cleanly and keeps View order primary.
		failed_no_support_html = render_customer_email(
			EMAIL_BUYER_RECEIPT,
			{
				**get_sample_gift_card_email_args(
					EMAIL_BUYER_RECEIPT, delivery_status="failed", support_email=""
				),
				"language": "en",
			},
		)["html"]
		self.assertNotIn("mailto:", failed_no_support_html)
		self.assertNotIn("Contact support", failed_no_support_html)
		self.assertIn('class="email-cta"', failed_no_support_html)
		self.assertIn(">View order</span></a>", failed_no_support_html)
		self.assertIn("for help.", failed_no_support_html)

		# RTL Arabic hygiene: isolated LTR money, bidi note, flipped borders, and WCAG AA contrast.
		with print_language("ar"):
			rtl_received_args = {**get_sample_gift_card_email_args(EMAIL_RECEIVED), "language": "ar"}
			rtl_received_args["brand"] = {
				**rtl_received_args["brand"],
				"name": "Commera",
				"legal_name": "Lifestyle Demo",
				"address": "",
				"tax_id": None,
			}
			rtl_received_args["gift_card"] = {
				**rtl_received_args["gift_card"],
				"currency": "INR",
				"initial_value_display": format_email_money(100.0, "INR", "ar"),
				"recipient_message": "Enjoy your gift! 🎉",
			}
			rtl_received_html = render_customer_email(EMAIL_RECEIVED, rtl_received_args)["html"]
			self.assertIn("margin-left:10px", rtl_received_html)
			self.assertNotIn("margin-right:10px", rtl_received_html)
			self.assertIn("border-right:3px solid #171717", rtl_received_html)
			self.assertNotIn("border-left:3px solid #171717", rtl_received_html)
			self.assertIn("white-space:pre-line", rtl_received_html)
			self.assertIn('<bdi dir="auto">Enjoy your gift! 🎉</bdi>', rtl_received_html)
			self.assertIn("color:#595959", rtl_received_html)
			self.assertIn(
				f'<span dir="ltr" style="unicode-bidi:isolate">{rtl_received_args["gift_card"]["initial_value_display"]}</span>',
				rtl_received_html,
			)
			self.assertIn("Lifestyle Demo.<br>", rtl_received_html)

			rtl_receipt_args = {**get_sample_gift_card_email_args(EMAIL_BUYER_RECEIPT), "language": "ar"}
			rtl_receipt_args["brand"] = {
				**rtl_receipt_args["brand"],
				"name": "Commera",
				"legal_name": "Lifestyle Demo",
				"address": "",
				"tax_id": None,
			}
			rtl_receipt_args["gift_card"] = {
				**rtl_receipt_args["gift_card"],
				"currency": "INR",
				"initial_value_display": format_email_money(100.0, "INR", "ar"),
			}
			rtl_receipt_html = render_customer_email(EMAIL_BUYER_RECEIPT, rtl_receipt_args)["html"]
			self.assertIn("padding-left:12px", rtl_receipt_html)
			self.assertNotIn("padding-right:12px", rtl_receipt_html)
			self.assertIn("margin-left:10px", rtl_receipt_html)
			self.assertNotIn("margin-right:10px", rtl_receipt_html)
			self.assertIn("border-right:3px solid #171717", rtl_receipt_html)
			self.assertIn(
				f'<span dir="ltr" style="unicode-bidi:isolate">{rtl_receipt_args["gift_card"]["initial_value_display"]}</span>',
				rtl_receipt_html,
			)
			self.assertIn('class="detail-grid-cell detail-grid-cell-first"', rtl_receipt_html)
			self.assertIn('class="detail-grid-cell detail-grid-cell-last"', rtl_receipt_html)
			self.assertIn(
				".detail-grid-cell { display: block !important; width: 100% !important;", rtl_receipt_html
			)
			self.assertIn("Lifestyle Demo.<br>", rtl_receipt_html)

	def test_failed_recipient_delivery_allows_correction_and_resend_then_relocks_after_send(self):
		from commera.api.admin.gift_cards import get_gift_card, resend_notification, update_gift_card
		from commera.emails.notifications import seed_customer_emails
		from commera.gift_cards.emails import (
			RECIPIENT_DELIVERY_PREFIX,
			get_store_support_email,
			send_purchase_emails_for_card,
		)
		from commera.gift_cards.ledger import issue as issue_gift_card

		seed_customer_emails()
		frappe.set_user(self.admin_user)

		issued = issue_gift_card(
			120.0,
			source="Manual",
			purchaser_email="buyer-fix@example.com",
			send_to_recipient=1,
			recipient_name="Sam",
			recipient_email="typo@bad.example",
			post_gl=0,
		)
		card_name = issued["gift_card"]["name"]
		send_purchase_emails_for_card(card_name)

		# While initial send is queued, recipient details remain locked.
		queued_detail = get_gift_card(card_name)
		self.assertEqual(queued_detail["delivery_status"], "queued")
		self.assertFalse(queued_detail["can_edit_recipient"])
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be changed"):
			update_gift_card(card_name, recipient_email="fixed@good.example")

		# Once the initial recipient email fails in the queue, merchant can fix the address and resend.
		recipient_queue_name = frappe.db.get_value(
			"Email Queue",
			{
				"reference_doctype": "Commera Gift Card",
				"reference_name": card_name,
				"message_id": ("like", f"{RECIPIENT_DELIVERY_PREFIX}%"),
			},
			"name",
		)
		self.assertTrue(recipient_queue_name)
		frappe.db.set_value("Email Queue", recipient_queue_name, "status", "Error", update_modified=False)

		failed_detail = get_gift_card(card_name)
		self.assertEqual(failed_detail["delivery_status"], "failed")
		self.assertTrue(failed_detail["can_edit_recipient"])

		updated = update_gift_card(card_name, recipient_email="fixed@good.example")
		self.assertEqual(updated["recipient_email"], "fixed@good.example")
		self.assertEqual(updated["delivery_status"], "failed")
		self.assertTrue(updated["can_edit_recipient"])

		resent = resend_notification(card_name, target="recipient")
		self.assertEqual(resent["recipient"], "fixed@good.example")

		resend_rows = frappe.get_all(
			"Email Queue",
			filters={
				"reference_doctype": "Commera Gift Card",
				"reference_name": card_name,
				"message_id": ("like", f"{RECIPIENT_DELIVERY_PREFIX}resend-%"),
			},
			pluck="name",
			order_by="creation desc",
		)
		self.assertEqual(len(resend_rows), 1)
		resend_recipients = frappe.get_all(
			"Email Queue Recipient",
			filters={"parent": resend_rows[0]},
			pluck="recipient",
		)
		self.assertEqual(resend_recipients, ["fixed@good.example"])

		# Re-locked while queued and after successful delivery.
		requeued_detail = get_gift_card(card_name)
		self.assertEqual(requeued_detail["delivery_status"], "queued")
		self.assertFalse(requeued_detail["can_edit_recipient"])
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be changed"):
			update_gift_card(card_name, recipient_email="other@example.com")

		frappe.db.set_value("Email Queue", resend_rows[0], "status", "Sent", update_modified=False)
		sent_detail = get_gift_card(card_name)
		self.assertEqual(sent_detail["delivery_status"], "sent")
		self.assertFalse(sent_detail["can_edit_recipient"])
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be changed"):
			update_gift_card(card_name, recipient_email="other@example.com")

		# Sent -> later resend Error MUST stay locked and report resend_failed even after 30-day queue retention.
		resend_notification(card_name, target="recipient")
		latest_resend = frappe.get_all(
			"Email Queue",
			filters={
				"reference_doctype": "Commera Gift Card",
				"reference_name": card_name,
				"message_id": ("like", f"{RECIPIENT_DELIVERY_PREFIX}resend-%"),
				"name": ("!=", resend_rows[0]),
			},
			pluck="name",
			order_by="creation desc",
			limit=1,
		)[0]
		frappe.db.set_value("Email Queue", latest_resend, "status", "Error", update_modified=False)
		failed_resend_detail = get_gift_card(card_name)
		self.assertEqual(failed_resend_detail["delivery_status"], "resend_failed")
		self.assertFalse(failed_resend_detail["can_edit_recipient"])
		self.assertTrue(failed_resend_detail["notification_delivered_at"])
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be changed"):
			update_gift_card(card_name, recipient_email="hijack@example.com")

		# Simulate 30-day Email Queue retention purging all earlier rows while the failed resend remains.
		frappe.db.delete("Email Queue", {"name": ("in", [recipient_queue_name, resend_rows[0]])})
		after_retention_detail = get_gift_card(card_name)
		self.assertEqual(after_retention_detail["delivery_status"], "resend_failed")
		self.assertFalse(after_retention_detail["can_edit_recipient"])
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be changed"):
			update_gift_card(card_name, recipient_email="hijack-after-retention@example.com")

		# Retention purging a failed FIRST send must preserve failed state and keep recipient editing unlocked.
		from commera.gift_cards.emails import sync_gift_card_delivery_outcomes

		first_fail_card = issue_gift_card(
			65.0,
			source="Manual",
			purchaser_email="buyer-first-fail@example.com",
			send_to_recipient=1,
			recipient_name="Tariq",
			recipient_email="typo-first@bad.example",
			post_gl=0,
		)["gift_card"]["name"]
		send_purchase_emails_for_card(first_fail_card)
		first_fail_queue = frappe.db.get_value(
			"Email Queue",
			{
				"reference_doctype": "Commera Gift Card",
				"reference_name": first_fail_card,
				"message_id": ("like", f"{RECIPIENT_DELIVERY_PREFIX}%"),
			},
			"name",
		)
		frappe.db.set_value("Email Queue", first_fail_queue, "status", "Error", update_modified=False)
		self.assertGreaterEqual(sync_gift_card_delivery_outcomes(), 1)
		frappe.db.delete("Email Queue", {"name": first_fail_queue})

		purged_fail_detail = get_gift_card(first_fail_card)
		self.assertEqual(purged_fail_detail["delivery_status"], "failed")
		self.assertTrue(purged_fail_detail["can_edit_recipient"])
		self.assertFalse(purged_fail_detail["notification_delivered_at"])

		# Resending to the same bad address after retention purge must NOT falsely stamp notification_delivered_at.
		resend_notification(first_fail_card, target="recipient")
		self.assertFalse(
			frappe.db.get_value("Commera Gift Card", first_fail_card, "notification_delivered_at")
		)
		post_purge_resend = frappe.db.get_value(
			"Email Queue",
			{
				"reference_doctype": "Commera Gift Card",
				"reference_name": first_fail_card,
				"message_id": ("like", f"{RECIPIENT_DELIVERY_PREFIX}resend-%"),
			},
			"name",
		)
		frappe.db.set_value("Email Queue", post_purge_resend, "status", "Error", update_modified=False)
		fixed_after_purge = update_gift_card(first_fail_card, recipient_email="tariq@good.example")
		self.assertEqual(fixed_after_purge["recipient_email"], "tariq@good.example")
		self.assertTrue(fixed_after_purge["can_edit_recipient"])

		# Scheduled sync persists notification_delivered_at for Sent cards even without a resend.
		synced_card = issue_gift_card(
			55.0,
			source="Manual",
			purchaser_email="buyer-sync@example.com",
			send_to_recipient=1,
			recipient_name="Noor",
			recipient_email="noor@example.com",
			post_gl=0,
		)["gift_card"]["name"]
		send_purchase_emails_for_card(synced_card)
		synced_queue = frappe.db.get_value(
			"Email Queue",
			{
				"reference_doctype": "Commera Gift Card",
				"reference_name": synced_card,
				"message_id": ("like", f"{RECIPIENT_DELIVERY_PREFIX}%"),
			},
			"name",
		)
		frappe.db.set_value("Email Queue", synced_queue, "status", "Sent", update_modified=False)
		self.assertGreaterEqual(sync_gift_card_delivery_outcomes(), 1)
		self.assertTrue(frappe.db.get_value("Commera Gift Card", synced_card, "notification_delivered_at"))

		# Support email uses customer-facing contact_email/company email and never falls back to SMTP no-reply.
		from unittest.mock import patch

		prev_contact = frappe.db.get_single_value("Commera Settings", "contact_email")
		self.addCleanup(frappe.db.set_single_value, "Commera Settings", "contact_email", prev_contact)
		frappe.db.set_single_value("Commera Settings", "contact_email", "care@shop.example")
		self.assertEqual(get_store_support_email(), "care@shop.example")
		frappe.db.set_single_value("Commera Settings", "contact_email", "")
		with patch(
			"commera.gift_cards.emails.EmailAccount.find_outgoing",
			return_value=frappe._dict(email_id="no-reply@shop.example"),
		):
			self.assertEqual(get_store_support_email(None), "")

	def test_shared_recipient_fixture_matches_storefront_js_parity(self):
		"""Locks Python recipient validation and summary output to the shared JS fixture."""
		import json
		from pathlib import Path
		from unittest.mock import patch

		from commera.gift_cards.presentation import format_recipient_summary
		from commera.gift_cards.recipient import validate_recipient_attributes

		fixture_path = (
			Path(__file__).resolve().parents[2]
			/ "packages"
			/ "storefront"
			/ "test"
			/ "gift-card-recipient-cases.json"
		)
		fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
		reference_today = fixture["reference_today"]

		for case in fixture["validation_cases"]:
			with self.subTest(validation=case["name"]):
				with patch("commera.gift_cards.recipient.today", return_value=reference_today):
					if case["ok"]:
						validate_recipient_attributes(case["draft"])
					else:
						with self.assertRaises(frappe.ValidationError) as ctx:
							validate_recipient_attributes(case["draft"])
						self.assertEqual(str(ctx.exception), case["message"])

		for case in fixture["summary_cases"]:
			with self.subTest(summary=case["name"]):
				self.assertEqual(format_recipient_summary(case["attributes"]), case["expected"])
