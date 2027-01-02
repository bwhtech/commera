# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from erpnext.controllers.item_variant import create_variant

from commera.api.admin.catalog import create_product, save_product_options, set_variant_price
from commera.api.storefront.browser_cart import update_variant
from commera.catalog.option_rules import SIZE_ATTRIBUTE
from commera.patches import add_size_option_values
from commera.sdk import catalog
from commera.tests.test_admin_catalog import DeleteProductTestCase


class TestVariantOptionValues(DeleteProductTestCase):
	def get_pages(self, item_template):
		configurator = frappe.db.get_value("Style Attribute Configurator", {"item_template": item_template})
		return frappe.get_all("Style Attribute Variant", filters={"configurator": configurator}, pluck="name")

	def get_option_values(self, item_template):
		return frappe.get_all(
			"Variant Option Value",
			filters={
				"parenttype": "Style Attribute Variant",
				"parent": ["in", self.get_pages(item_template)],
			},
			fields=["item_code", "attribute", "value", "position"],
			order_by="item_code asc, position asc",
		)

	def get_sizes(self, item_template):
		return frappe.get_all(
			"Color Size Item",
			filters={
				"parenttype": "Style Attribute Variant",
				"parent": ["in", self.get_pages(item_template)],
			},
			fields=["item_code", "size"],
			order_by="item_code asc",
		)

	def get_size_options(self, item_template):
		return [
			{"item_code": row.item_code, "attribute": SIZE_ATTRIBUTE, "value": row.size, "position": 2}
			for row in self.get_sizes(item_template)
		]

	def add_size_values(self, values):
		size = frappe.get_doc("Item Attribute", SIZE_ATTRIBUTE)
		listed = {row.attribute_value for row in size.item_attribute_values}
		for value in values:
			if value not in listed:
				size.append(
					"item_attribute_values", {"attribute_value": value, "abbr": f"{value}{self.suffix}"}
				)
		size.save()

	def add_product_with_attributes(self, attribute_values):
		item_template = frappe.new_doc("Item")
		item_template.item_code = f"Option Values {frappe.generate_hash(length=6).upper()}"
		item_template.item_name = item_template.item_code
		item_template.item_group = self.item_group
		item_template.stock_uom = "Nos"
		item_template.has_variants = 1
		item_template.variant_based_on = "Item Attribute"
		for attribute in attribute_values:
			item_template.append("attributes", {"attribute": attribute})
		item_template.insert()

		for size in attribute_values[SIZE_ATTRIBUTE]:
			values = {attribute: values[0] for attribute, values in attribute_values.items()}
			values[SIZE_ATTRIBUTE] = size
			create_variant(item_template.name, values).insert()

		configurator = frappe.new_doc("Style Attribute Configurator")
		configurator.item_template = item_template.name
		configurator.item_attribute = self.colour_attribute
		configurator.flags.skip_variant_generation = True
		configurator.insert()
		configurator.generate_variants()
		return item_template.name

	def test_each_variant_gets_its_size_as_an_option_value(self):
		item_template = self.add_product()

		self.assertEqual(len(self.get_sizes(item_template)), 2)
		self.assertEqual(self.get_option_values(item_template), self.get_size_options(item_template))

	def test_editing_the_options_rewrites_the_option_values(self):
		item_template = self.add_product()
		material = self.make_named_attribute("Material", ["Cotton", "Linen"])

		save_product_options(
			item_template,
			options=[
				{"attribute": self.colour_attribute, "values": ["Crimson"]},
				{"attribute": SIZE_ATTRIBUTE, "values": ["S", "M"]},
				{"attribute": material, "values": ["Cotton", "Linen"]},
			],
		)

		listed = {row.item_code for row in self.get_sizes(item_template)}
		option_values = [row for row in self.get_option_values(item_template) if row.item_code in listed]
		self.assertEqual(len(listed), 4)
		self.assertEqual(len(option_values), 8)
		self.assertEqual(
			{(row.attribute, row.position) for row in option_values}, {(SIZE_ATTRIBUTE, 2), (material, 3)}
		)
		self.assertEqual(
			{row.value for row in option_values if row.attribute == material}, {"Cotton", "Linen"}
		)

	def test_a_third_attribute_takes_the_position_after_size(self):
		self.add_size_values(["S", "M"])
		material = self.make_named_attribute("Material", ["Cotton"])
		item_template = self.add_product_with_attributes(
			{self.colour_attribute: ["Crimson"], SIZE_ATTRIBUTE: ["S", "M"], material: ["Cotton"]}
		)

		option_values = self.get_option_values(item_template)
		self.assertEqual(len(option_values), 4)
		for row in self.get_sizes(item_template):
			size = frappe.db.get_value(
				"Item Variant Attribute",
				{"parent": row.item_code, "attribute": SIZE_ATTRIBUTE},
				"attribute_value",
			)
			self.assertEqual(row.size, f"{size} / Cotton")
			self.assertEqual(
				[
					(option.attribute, option.value, option.position)
					for option in option_values
					if option.item_code == row.item_code
				],
				[(SIZE_ATTRIBUTE, size, 2), (material, "Cotton", 3)],
			)

	def test_a_fourth_option_is_refused(self):
		self.add_size_values(["S"])
		material = self.make_named_attribute("Material", ["Cotton"])
		fit = self.make_named_attribute("Fit", ["Slim"])

		with self.assertRaisesRegex(frappe.ValidationError, "at most 3 options"):
			self.add_product_with_attributes(
				{
					self.colour_attribute: ["Crimson"],
					SIZE_ATTRIBUTE: ["S"],
					material: ["Cotton"],
					fit: ["Slim"],
				}
			)

	def test_the_patch_backfills_sizes_once(self):
		item_template = self.add_product()
		frappe.db.delete(
			"Variant Option Value",
			{"parenttype": "Style Attribute Variant", "parent": ["in", self.get_pages(item_template)]},
		)

		add_size_option_values.execute()
		add_size_option_values.execute()

		self.assertEqual(self.get_option_values(item_template), self.get_size_options(item_template))


class TestStorefrontVariantOptions(DeleteProductTestCase):
	def setUp(self):
		super().setUp()
		item_template = self.add_product()
		self.material = self.make_named_attribute("Material", ["Cotton", "Linen"])
		save_product_options(
			item_template,
			options=[
				{"attribute": self.colour_attribute, "values": ["Crimson"]},
				{"attribute": SIZE_ATTRIBUTE, "values": ["S", "M"]},
				{"attribute": self.material, "values": ["Cotton", "Linen"]},
			],
		)
		self.page = self.publish(item_template)
		self.item_codes = {row.size: row.item_code for row in self.page.sizes}

	def publish(self, item_template):
		configurator = frappe.db.get_value("Style Attribute Configurator", {"item_template": item_template})
		page = frappe.get_doc("Style Attribute Variant", {"configurator": configurator})
		frappe.db.set_value("Style Attribute Variant", page.name, "is_published", 1)
		return page

	def test_each_option_after_the_colour_gets_its_own_picker(self):
		product = catalog.get_product(self.page.route)

		self.assertEqual(
			[
				(option["name"], [value["value"] for value in option["values"]])
				for option in product["options"]
			],
			[
				(self.colour_attribute, ["Crimson"]),
				(SIZE_ATTRIBUTE, ["S", "M"]),
				(self.material, ["Cotton", "Linen"]),
			],
		)
		self.assertEqual(
			{variant["id"]: variant["options"] for variant in product["variants"]},
			{
				self.item_codes[f"{size} / {material}"]: [
					{"name": SIZE_ATTRIBUTE, "value": size},
					{"name": self.material, "value": material},
				]
				for size in ("S", "M")
				for material in ("Cotton", "Linen")
			},
		)

	def test_a_one_size_product_shows_no_picker(self):
		item_template = create_product(
			title=f"One Size {self.suffix}",
			category=self.item_group,
			options=[{"attribute": self.colour_attribute, "values": ["Crimson"]}],
		)["name"]

		product = catalog.get_product(self.publish(item_template).route)

		self.assertEqual([option["name"] for option in product["options"]], [self.colour_attribute])
		self.assertEqual(product["variants"][0]["options"], [{"name": SIZE_ATTRIBUTE, "value": "One Size"}])

	def test_the_variant_item_code_picks_the_variant_and_an_old_size_link_still_does(self):
		medium_linen = self.item_codes["M / Linen"]

		self.assertEqual(
			catalog.get_product(self.page.route, variant=medium_linen)["selected_variant_id"], medium_linen
		)
		self.assertEqual(
			catalog.get_product(self.page.route, "M / Linen")["selected_variant_id"], medium_linen
		)
		self.assertEqual(
			catalog.get_product(self.page.route, "S / Cotton", medium_linen)["selected_variant_id"],
			medium_linen,
		)

	def test_the_product_page_reads_the_variant_from_the_query(self):
		from commera.themes.commera_standard.pages.products import details

		medium_linen = self.item_codes["M / Linen"]
		self.assertIn("variant", details.ssr_query_params)
		frappe.local.form_dict = frappe._dict(route=self.page.route, variant=medium_linen)
		self.addCleanup(setattr, frappe.local, "form_dict", frappe._dict())

		context = details.get_context(frappe._dict())

		self.assertEqual(context.product["selected_variant_id"], medium_linen)

	def test_the_cart_switches_to_a_variant_by_its_item_code_or_its_size(self):
		medium_linen = self.item_codes["M / Linen"]
		set_variant_price(self.page.name, default_rate=100)

		self.assertEqual(
			update_variant(self.page.name, variant=medium_linen)["variant"]["item_code"], medium_linen
		)
		self.assertEqual(
			update_variant(self.page.name, size="M / Linen")["variant"]["item_code"], medium_linen
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Selected size not found"):
			update_variant(self.page.name, variant="NO-SUCH-ITEM")
