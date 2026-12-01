from types import SimpleNamespace

import frappe

from commera.api.admin.catalog import (
	create_product,
	get_product,
	save_all_variant_values,
	save_product_options,
	set_variant_price,
)
from commera.shipping.fulfilment import build_parcels
from commera.shipping.item_specs import (
	DEFAULT_PARCEL_DIMENSIONS,
	get_parcel_dimensions,
	get_shared_specs,
	get_shipping_specs,
)
from commera.tests.test_admin_catalog import DeleteProductTestCase
from commera.tests.test_product_onboarding import ProductOnboardingTestCase


class TestAllVariantValues(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		self.small, self.medium = self.size_item_codes

	def get_sizes(self):
		return {size["item_code"]: size for size in get_product(self.item_template)["variants"][0]["sizes"]}

	def test_a_price_for_all_variants_writes_every_variant(self):
		set_variant_price(self.variant.name, default_rate=90, sale_rate=80)

		save_all_variant_values(self.item_template, default_rate=120, sale_rate=100)

		sizes = self.get_sizes()
		for item_code in (self.small, self.medium):
			self.assertEqual((sizes[item_code]["default_rate"], sizes[item_code]["sale_rate"]), (120, 100))
		self.assertFalse(frappe.db.exists("Item Price", {"item_code": self.item_template}))

	def test_a_variant_with_another_price_keeps_it_until_all_are_set(self):
		save_all_variant_values(self.item_template, default_rate=120, sale_rate=100)
		self.variant.save_size_prices([{"item_code": self.small, "default_rate": 90, "sale_rate": 80}])

		sizes = self.get_sizes()
		self.assertEqual(sizes[self.small]["sale_rate"], 80)
		self.assertEqual(sizes[self.medium]["sale_rate"], 100)

	def test_weight_and_package_size_write_every_variant_in_kg(self):
		save_all_variant_values(self.item_template, weight=2, length=40, width=30, height=20)

		sizes = self.get_sizes()
		for item_code in (self.small, self.medium):
			size = sizes[item_code]
			self.assertEqual((size["weight"], size["length"], size["width"], size["height"]), (2, 40, 30, 20))
		self.assertFalse(frappe.db.get_value("Item", self.item_template, "custom_package_length"))

	def test_a_differing_variant_leaves_that_value_unshared(self):
		save_all_variant_values(self.item_template, weight=2, length=40)
		frappe.db.set_value("Item", self.medium, "weight_per_unit", 1)

		shared = get_shared_specs(list(get_shipping_specs([self.small, self.medium]).values()))

		self.assertEqual(shared, {"length": 40})

	def test_one_value_leaves_the_others_alone(self):
		save_all_variant_values(self.item_template, weight=2, length=40)

		save_all_variant_values(self.item_template, height=5)

		size = self.get_sizes()[self.small]
		self.assertEqual((size["weight"], size["length"], size["height"]), (2, 40, 5))

	def test_a_negative_size_or_a_zero_price_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			save_all_variant_values(self.item_template, length=-1)
		with self.assertRaises(frappe.ValidationError):
			save_all_variant_values(self.item_template, sale_rate=0)


class TestNewVariantValues(DeleteProductTestCase):
	def setUp(self):
		super().setUp()
		self.item_template = create_product(
			title=f"Values Product {frappe.generate_hash(length=6).upper()}",
			collection=self.item_group,
			options=[
				{"attribute": self.colour_attribute, "values": ["Crimson"]},
				{"attribute": "Size", "values": ["S", "M"]},
			],
			price=500,
			sale_price=400,
		)["name"]

	def get_size(self, option, size):
		variant = next(row for row in get_product(self.item_template)["variants"] if row["option"] == option)
		return next(row for row in variant["sizes"] if row["size"] == size)

	def test_a_new_variant_takes_the_shared_price_weight_and_size(self):
		save_all_variant_values(self.item_template, weight=1.5, length=30, width=20)
		medium = self.get_size("Crimson", "M")
		frappe.db.set_value("Item", medium["item_code"], "custom_package_width", 25)

		save_product_options(self.item_template, add=[{"option": "Crimson", "size": "L"}])

		large = self.get_size("Crimson", "L")
		self.assertEqual((large["default_rate"], large["sale_rate"]), (500, 400))
		self.assertEqual((large["weight"], large["length"], large["width"]), (1.5, 30, 0))


class TestShippingSpecs(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		self.small, self.medium = self.size_item_codes
		save_all_variant_values(self.item_template, weight=2, length=40, width=30, height=20)

	def test_each_variant_ships_at_its_own_weight_and_size(self):
		frappe.db.set_value("Item", self.medium, {"weight_per_unit": 1, "custom_package_length": 50})

		specs = get_shipping_specs([self.small, self.medium])

		self.assertEqual((specs[self.small]["weight"], specs[self.small]["length"]), (2, 40))
		self.assertEqual((specs[self.medium]["weight"], specs[self.medium]["length"]), (1, 50))

	def test_a_parcel_takes_the_largest_side_and_the_default_box_for_an_unknown_size(self):
		specs = get_shipping_specs([self.small])

		self.assertEqual(
			get_parcel_dimensions(list(specs.values())), {"length": 40, "width": 30, "height": 20}
		)
		self.assertEqual(get_parcel_dimensions([{"length": 10}]), {**DEFAULT_PARCEL_DIMENSIONS, "length": 10})
		self.assertEqual(get_parcel_dimensions([]), DEFAULT_PARCEL_DIMENSIONS)

	def test_a_delivery_uses_each_variant_weight_and_size(self):
		delivery_note = SimpleNamespace(items=[frappe._dict(item_code=self.small, qty=3, total_weight=0)])

		(parcel,) = build_parcels(delivery_note)

		self.assertEqual(parcel, {"length": 40, "width": 30, "height": 20, "weight": 6, "count": 1})
