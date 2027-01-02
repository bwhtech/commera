import frappe
from erpnext.controllers.item_variant import create_variant
from frappe.contacts.doctype.address.address import get_address_display
from frappe.utils import getdate
from frappe.website.serve import get_response_content
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.api.admin.catalog import (
	get_product,
	get_products,
	save_product_options,
)
from commera.api.admin.theme import activate_theme
from commera.api.admin.variant_pricing import set_variant_prices
from commera.catalog.collection_products import add_category_collection
from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	DEFAULT_OPTION_VALUE,
	DEFAULT_SIZE_VALUE,
	ensure_attribute_exists,
)
from commera.catalog.pricing import get_size_item_codes
from commera.localization.routing import localize_request
from commera.sdk.catalog import get_product_cards_for
from commera.tests.test_admin_orders import COMPANY, CURRENCY, ensure_fiscal_year
from commera.tests.test_product_onboarding import ProductOnboardingTestCase
from commera.www.account.orders.index import get_orders_list
from commera.www.cart.checkout import get_checkout_items


class TestPlainItemProducts(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		ensure_attribute_exists(DEFAULT_OPTION_ATTRIBUTE, DEFAULT_OPTION_VALUE, "STD")
		self.plain_item = self.make_plain_item()
		self.plain_variant = self.wrap_item(
			self.plain_item,
			DEFAULT_OPTION_ATTRIBUTE,
			DEFAULT_OPTION_VALUE,
			{DEFAULT_SIZE_VALUE: self.plain_item},
		)

	def wrap_item(self, item_template, option_attribute, option_value, sizes_by_label):
		configurator = frappe.new_doc("Style Attribute Configurator")
		configurator.item_template = item_template
		configurator.item_attribute = option_attribute
		configurator.flags.skip_variant_generation = True
		configurator.insert()

		variant = frappe.new_doc("Style Attribute Variant")
		variant.configurator = configurator.name
		variant.item_style = item_template
		variant.attribute_value = option_value
		variant.display_name = frappe.db.get_value("Item", item_template, "item_name")
		for label, item_code in sizes_by_label.items():
			variant.append("sizes", {"size": label, "item_code": item_code})
		variant.insert()
		return variant

	def make_quotation(self, item_code):
		quotation = frappe.new_doc("Quotation")
		quotation.quotation_to = "Customer"
		quotation.party_name = self.make_customer()
		quotation.company = COMPANY
		quotation.currency = CURRENCY
		quotation.conversion_rate = 1
		quotation.append("items", {"item_code": item_code, "qty": 1, "rate": 499})
		quotation.flags.ignore_permissions = True
		quotation.insert()
		return quotation

	def make_sales_order(self, item_code):
		ensure_fiscal_year()
		sales_order = frappe.new_doc("Sales Order")
		sales_order.customer = self.make_customer()
		sales_order.company = COMPANY
		sales_order.currency = CURRENCY
		sales_order.conversion_rate = 1
		sales_order.transaction_date = getdate()
		sales_order.delivery_date = getdate()
		sales_order.append(
			"items",
			{
				"item_code": item_code,
				"qty": 1,
				"rate": 499,
				"warehouse": frappe.db.get_value("Warehouse", {"is_group": 0, "company": COMPANY}),
			},
		)
		sales_order.flags.ignore_permissions = True
		sales_order.insert()
		return sales_order.name

	def make_customer(self):
		customer = frappe.new_doc("Customer")
		customer.customer_name = f"Plain Item Shopper {frappe.generate_hash(length=8)}"
		customer.customer_type = "Individual"
		customer.insert(ignore_permissions=True)
		return customer.name

	def test_products_list_shows_the_plain_item_with_price_and_stock(self):
		set_variant_prices(self.plain_item, default_rate=499)
		self.plain_variant.receive_stock({self.plain_item: 4}, {self.plain_item: 100})

		listed = {row["name"]: row for row in get_products(search=self.plain_item)["products"]}

		product = listed[self.plain_item]
		self.assertEqual((product["price_from"], product["price_to"], product["stock"]), (499, 499, 4))

	def test_the_product_card_has_no_colour_for_the_standard_option(self):
		set_variant_prices(self.plain_item, default_rate=499)
		self.plain_variant.receive_stock({self.plain_item: 4}, {self.plain_item: 100})
		self.plain_variant.db_set("is_published", 1)

		(card,) = get_product_cards_for([self.plain_variant.name])

		self.assertIsNone(card["color"])

	def test_price_editing_finds_the_plain_item_itself(self):
		self.assertEqual(get_size_item_codes(self.plain_item), [self.plain_item])

		set_variant_prices(self.plain_item, default_rate=250, sale_rate=200)

		self.assertEqual(self.get_price(self.plain_item, self.default_price_list), 250)
		self.assertEqual(self.get_price(self.plain_item, self.sale_price_list), 200)

	def test_checkout_lists_the_plain_item_as_one_size(self):
		lines = get_checkout_items(self.make_quotation(self.plain_item))

		self.assertEqual(
			[(line.item_code, line.size) for line in lines], [(self.plain_item, DEFAULT_SIZE_VALUE)]
		)

	def test_checkout_lists_a_template_without_a_size_attribute_by_its_label(self):
		material = frappe.new_doc("Item Attribute")
		material.attribute_name = f"Plain Material {self.suffix}"
		material.append("item_attribute_values", {"attribute_value": "Cotton", "abbr": "COT"})
		material.insert()
		item_template = self.make_item_template_with(material.name)
		cotton_item = create_variant(item_template, {material.name: "Cotton"})
		cotton_item.insert()
		self.wrap_item(item_template, material.name, "Cotton", {DEFAULT_SIZE_VALUE: cotton_item.name})

		lines = get_checkout_items(self.make_quotation(cotton_item.name))

		self.assertEqual(
			[(line.item_code, line.size) for line in lines], [(cotton_item.name, DEFAULT_SIZE_VALUE)]
		)

	def test_order_page_shows_the_plain_item_line(self):
		sales_order = self.make_sales_order(self.plain_item)

		_total, orders = get_orders_list([sales_order], owned_only=False)

		lines = frappe.parse_json(orders[0]["items"])
		self.assertEqual(
			[(line["item_code"], line["size"]) for line in lines], [(self.plain_item, DEFAULT_SIZE_VALUE)]
		)

	def test_order_page_hides_an_order_of_items_that_are_not_store_products(self):
		sales_order = self.make_sales_order(self.make_plain_item())

		_total, orders = get_orders_list([sales_order], owned_only=False)

		self.assertEqual(orders, [])

	def test_a_size_variant_keeps_its_size_attribute_on_the_order_page(self):
		sales_order = self.make_sales_order(self.size_item_codes[0])

		_total, orders = get_orders_list([sales_order], owned_only=False)

		self.assertEqual([line["size"] for line in frappe.parse_json(orders[0]["items"])], ["S"])

	def test_order_page_shows_one_whole_pickup_address_when_the_store_has_two(self):
		warehouse = frappe.db.get_value("Warehouse", {"is_group": 0, "company": COMPANY})
		for modified, line, city, pincode in (
			("2026-01-01", "1 Apple Street", "Pune", "411001"),
			("2099-01-01", "9 Zebra Road", "Agra", "282001"),
		):
			address = frappe.get_doc(
				{
					"doctype": "Address",
					"address_title": f"{line} {self.suffix}",
					"address_type": "Shop",
					"address_line1": line,
					"city": city,
					"pincode": pincode,
					"country": "India",
					"links": [{"link_doctype": "Warehouse", "link_name": warehouse}],
				}
			)
			address.flags.ignore_validate = True
			address.insert(ignore_permissions=True, ignore_mandatory=True)
			address.db_set("modified", modified, update_modified=False)
		sales_order = self.make_sales_order(self.plain_item)
		frappe.db.set_value("Sales Order", sales_order, "custom_store", warehouse)

		_total, (order,) = get_orders_list([sales_order], owned_only=False)

		self.assertEqual(
			(order.pickup_address_line_1, order.pickup_city, order.pickup_pincode),
			("9 Zebra Road", "Agra", "282001"),
		)
		self.assertEqual(len(frappe.parse_json(order["items"])), 1)

	def test_a_plain_item_offers_no_options_to_edit(self):
		self.assertFalse(get_product(self.plain_item)["can_edit_options"])

	def test_editing_options_of_a_plain_item_is_refused(self):
		with self.assertRaisesRegex(frappe.ValidationError, "without variants"):
			save_product_options(self.plain_item, add=[[DEFAULT_OPTION_VALUE, "Large"]])

	def test_a_plain_product_joins_its_collections_and_keeps_its_item_group(self):
		other_group = self.make_item_group_named(f"Plain Other {self.suffix}")
		item = frappe.get_doc("Item", self.plain_item)
		item.set("custom_collections", [{"item_group": other_group}, {"item_group": self.item_group}])
		item.save()

		configurator = frappe.db.get_value("Style Attribute Configurator", {"item_template": self.plain_item})
		self.assertEqual(frappe.db.get_value("Item", self.plain_item, "item_group"), self.item_group)
		self.assertIn(
			configurator,
			frappe.get_all(
				"Collection Product",
				filters={"parent": add_category_collection(other_group)},
				pluck="product",
			),
		)

	def make_item_template_with(self, attribute):
		item = frappe.new_doc("Item")
		item.item_code = f"PLAIN-TEMPLATE-{frappe.generate_hash(length=8).upper()}"
		item.item_name = item.item_code
		item.item_group = self.item_group
		item.stock_uom = "Nos"
		item.has_variants = 1
		item.variant_based_on = "Item Attribute"
		item.append("attributes", {"attribute": attribute})
		item.insert()
		return item.name

	def make_item_group_named(self, name):
		item_group = frappe.new_doc("Item Group")
		item_group.item_group_name = name
		item_group.parent_item_group = "All Item Groups"
		item_group.custom_displayname = name
		item_group.insert()
		return item_group.name

	def test_order_pages_show_the_shipping_address_as_text(self):
		activate_theme("Shop Base Theme")
		name = self.make_sales_order(self.plain_item)
		sales_order = frappe.get_doc("Sales Order", name)
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": f"Home {self.suffix}",
				"address_type": "Shipping",
				"address_line1": "B & J's",
				"city": "Pune",
				"country": "India",
				"links": [{"link_doctype": "Customer", "link_name": sales_order.customer}],
			}
		)
		address.flags.ignore_validate = True
		address.insert(ignore_permissions=True, ignore_mandatory=True)
		# The shopper's own text reaches the address after the first save, past the name rules.
		address.db_set("address_line1", "B & J's <i>Way</i>")
		sales_order.shipping_address_name = address.name
		sales_order.shipping_address = get_address_display(address.name)
		sales_order.save(ignore_permissions=True)
		frappe.db.set_value("Style Attribute Variant", self.plain_variant.name, "display_name", "S & P")

		detail = self.render_account_page("/account/orders/detail", order_id=name)
		listing = self.render_account_page("/account/orders")

		self.assertIn("B &amp; J&#39;s Way, Pune", detail)
		self.assertIn("B &amp; J&#39;s Way, Pune", listing)
		self.assertIn("<bdi>S &amp; P</bdi>", detail)
		for html in (detail, listing):
			self.assertNotIn("<i>Way", html)
			self.assertNotIn("&amp;amp;", html)

	def render_account_page(self, path, **query):
		self.addCleanup(setattr, frappe.local, "form_dict", frappe.local.form_dict)
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		self.addCleanup(frappe.clear_cache)
		frappe.local.request = Request(EnvironBuilder(path=path, query_string=query).get_environ())
		frappe.local.form_dict = frappe._dict(query)
		localize_request()
		return get_response_content(frappe.local.request.path)
