# Copyright (c) 2025, company@bwhstudios.com and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from commera.commera_ecommerce.report.items_without_stock.items_without_stock import (
	bulk_publish,
	bulk_unpublish,
)
from commera.tests.test_order_access import make_website_user


class TestBulkPublishVariants(IntegrationTestCase):
	def test_a_shopper_cannot_publish_or_unpublish_from_the_stock_report(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(make_website_user())

		for action, filters in ((bulk_publish, {"unpublished_but_has_stock": 1}), (bulk_unpublish, {})):
			with self.subTest(action=action.__name__), self.assertRaises(frappe.PermissionError):
				action(filters)
