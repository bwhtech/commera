# Copyright (c) 2025, company@bwhstudios.com and Contributors
# See license.txt

import frappe

from commera.commera_ecommerce.report.items_without_stock.items_without_stock import (
	bulk_publish,
	bulk_unpublish,
)
from commera.tests.test_order_access import make_website_user
from commera.tests.test_product_onboarding import ProductOnboardingTestCase

# Frappe 16 cannot build the test records of Brand: its links lead to Payment Gateway, which no app here has.
IGNORE_TEST_RECORD_DEPENDENCIES = ["Brand"]


class TestBulkPublishVariants(ProductOnboardingTestCase):
	def test_a_shopper_cannot_publish_or_unpublish_from_the_stock_report(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(make_website_user())

		for action, filters in ((bulk_publish, {"unpublished_but_has_stock": 1}), (bulk_unpublish, {})):
			with self.subTest(action=action.__name__), self.assertRaises(frappe.PermissionError):
				action(filters)

	def test_unpublish_takes_only_the_report_rows(self):
		in_stock_item = self.make_size_item("L")
		in_stock = self.make_style_attribute_variant({"L": in_stock_item})
		frappe.get_doc(
			{"doctype": "Bin", "item_code": in_stock_item, "warehouse": self.warehouse, "actual_qty": 5}
		).insert(ignore_permissions=True)
		for variant in (self.variant.name, in_stock.name):
			frappe.db.set_value("Style Attribute Variant", variant, "is_published", 1)

		bulk_unpublish({"published_but_no_stock": 1})

		self.assertEqual(frappe.db.get_value("Style Attribute Variant", self.variant.name, "is_published"), 0)
		self.assertEqual(frappe.db.get_value("Style Attribute Variant", in_stock.name, "is_published"), 1)
