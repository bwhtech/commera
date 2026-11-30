import frappe

from commera.api.admin.catalog import create_product, get_product, set_variant_price
from commera.api.admin.product_defaults import remove_variant_price, set_product_defaults
from commera.api.variant_pricing import get_size_prices
from commera.card_prices import card_prices_query
from commera.shipping.fulfilment import build_parcels
from commera.shipping.item_specs import DEFAULT_PARCEL_DIMENSIONS, get_parcel_dimensions, get_shipping_specs
from commera.tests.test_product_onboarding import ProductOnboardingTestCase


class TestDefaultPrices(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		self.small, self.medium = self.size_item_codes
		set_product_defaults(self.item_template, default_rate=120, sale_rate=100)

	def rates(self, item_code):
		price = get_size_prices([item_code])[item_code]
		return price["default_rate"], price["sale_rate"], price["overrides_price"]

	def card_price(self):
		(row,) = card_prices_query(self.sale_price_list, self.default_price_list, [self.variant.name]).run(
			as_dict=True
		)
		return row.effective_price

	def has_own_price(self, item_code):
		return bool(frappe.db.exists("Item Price", {"item_code": item_code}))

	def test_a_variant_without_its_own_price_sells_at_the_default(self):
		self.assertEqual(self.rates(self.small), (120, 100, False))
		self.assertFalse(self.has_own_price(self.small))
		self.assertEqual(self.card_price(), 100)

	def test_a_variant_price_overrides_the_default(self):
		self.variant.save_size_prices([{"item_code": self.small, "default_rate": 90, "sale_rate": 80}])

		self.assertEqual(self.rates(self.small), (90, 80, True))
		self.assertEqual(self.rates(self.medium), (120, 100, False))
		self.assertEqual(self.card_price(), 80)

	def test_a_variant_price_equal_to_the_default_removes_the_override(self):
		set_variant_price(self.variant.name, default_rate=90, sale_rate=80)

		set_variant_price(self.variant.name, default_rate=120, sale_rate=100)

		self.assertFalse(self.has_own_price(self.small) or self.has_own_price(self.medium))
		self.assertEqual(self.rates(self.small), (120, 100, False))

	def test_using_the_product_default_clears_the_override(self):
		set_variant_price(self.variant.name, default_rate=90, sale_rate=80)

		self.assertEqual(remove_variant_price(self.variant.name), {"updated": 4})

		self.assertEqual(self.rates(self.small), (120, 100, False))
		self.assertEqual(self.card_price(), 100)

	def test_changing_the_default_moves_only_the_variants_without_their_own_price(self):
		self.variant.save_size_prices([{"item_code": self.small, "default_rate": 90, "sale_rate": 80}])

		set_product_defaults(self.item_template, default_rate=150, sale_rate=130)

		self.assertEqual(self.rates(self.small), (90, 80, True))
		self.assertEqual(self.rates(self.medium), (150, 130, False))

	def test_clearing_the_default_leaves_a_variant_without_its_own_price_unpriced(self):
		set_product_defaults(self.item_template, default_rate=0, sale_rate=0)

		self.assertNotIn(self.small, get_size_prices([self.small]))
		with self.assertRaises(frappe.ValidationError):
			remove_variant_price(self.variant.name)

	def test_a_default_compare_at_below_the_default_price_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			set_product_defaults(self.item_template, default_rate=80, sale_rate=100)


class TestCreateProductDefaults(ProductOnboardingTestCase):
	def test_the_dialog_price_is_the_product_default(self):
		item_template = create_product(
			title=f"Default Price Product {self.suffix}",
			collection=self.item_group,
			price=500,
			sale_price=400,
		)["name"]

		product = get_product(item_template)
		self.assertEqual((product["defaults"]["default_rate"], product["defaults"]["sale_rate"]), (500, 400))
		(size,) = product["variants"][0]["sizes"]
		self.assertEqual(
			(size["default_rate"], size["sale_rate"], size["overrides_price"]), (500, 400, False)
		)
		self.assertFalse(frappe.db.exists("Item Price", {"item_code": size["item_code"]}))


class TestShippingDefaults(ProductOnboardingTestCase):
	def setUp(self):
		super().setUp()
		self.small, self.medium = self.size_item_codes
		set_product_defaults(self.item_template, weight=2, length=40, width=30, height=20)
		self.template_uom = frappe.db.get_value("Item", self.item_template, "weight_uom")

	def test_a_variant_without_its_own_weight_and_size_ships_at_the_default(self):
		specs = get_shipping_specs([self.small])[self.small]

		self.assertEqual((specs["weight"], specs["length"], specs["width"], specs["height"]), (2, 40, 30, 20))

	def test_a_variant_weight_and_size_override_the_default(self):
		frappe.db.set_value(
			"Item",
			self.medium,
			{"weight_per_unit": 1, "weight_uom": self.template_uom, "custom_package_length": 50},
		)

		specs = get_shipping_specs([self.medium])[self.medium]

		self.assertEqual((specs["weight"], specs["length"], specs["width"]), (1, 50, 30))

	def test_a_parcel_takes_the_largest_side_and_the_default_box_for_an_unknown_size(self):
		specs = get_shipping_specs([self.small])

		self.assertEqual(
			get_parcel_dimensions(list(specs.values())), {"length": 40, "width": 30, "height": 20}
		)
		self.assertEqual(get_parcel_dimensions([{"length": 10}]), {**DEFAULT_PARCEL_DIMENSIONS, "length": 10})
		self.assertEqual(get_parcel_dimensions([]), DEFAULT_PARCEL_DIMENSIONS)

	def test_a_delivery_falls_back_to_the_default_weight_and_size(self):
		delivery_note = frappe._dict(items=[frappe._dict(item_code=self.small, qty=3, total_weight=0)])

		(parcel,) = build_parcels(delivery_note)

		self.assertEqual(parcel, {"length": 40, "width": 30, "height": 20, "weight": 6, "count": 1})

	def test_a_variant_holding_the_copied_default_weight_follows_a_new_default(self):
		frappe.db.set_value("Item", self.small, {"weight_per_unit": 2, "weight_uom": self.template_uom})
		frappe.db.set_value("Item", self.medium, {"weight_per_unit": 1, "weight_uom": self.template_uom})

		set_product_defaults(self.item_template, weight=3)

		self.assertEqual(get_shipping_specs([self.small])[self.small]["weight"], 3)
		self.assertEqual(get_shipping_specs([self.medium])[self.medium]["weight"], 1)

	def test_a_negative_size_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			set_product_defaults(self.item_template, length=-1)
