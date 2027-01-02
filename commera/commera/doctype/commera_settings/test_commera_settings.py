# Copyright (c) 2025, company@bwhstudios.com and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.tests.test_order_access import make_staff_user, make_website_user


class TestCommeraSettings(IntegrationTestCase):
	def test_a_shopper_cannot_run_the_settings_actions(self):
		"""run_doc_method checks only read, which every logged-in user holds on this Single."""
		settings = frappe.get_doc("Commera Settings")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(make_website_user())

		actions = {
			"publish_all_items": settings.publish_all_items,
			"install_demo_data": settings.install_demo_data,
			"sync_item_group_mapping_to_ecommerce_items": settings.sync_item_group_mapping_to_ecommerce_items,
			"enqueue_publish_all_variants": lambda: settings.enqueue_publish_all_variants("Colour"),
		}
		for name, action in actions.items():
			with self.subTest(action=name), self.assertRaises(frappe.PermissionError):
				action()

	def test_publishing_all_items_needs_the_right_to_publish_products(self):
		settings = frappe.get_doc("Commera Settings")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(make_staff_user("Website Manager"))

		self.assertTrue(settings.has_permission("write"))
		with patch.object(frappe, "enqueue") as enqueue, self.assertRaises(frappe.PermissionError):
			settings.publish_all_items()
		enqueue.assert_not_called()

	def test_publishing_all_items_requires_system_manager(self):
		settings = frappe.get_doc("Commera Settings")
		self.addCleanup(frappe.set_user, "Administrator")
		user = make_staff_user("Website Manager")
		user_doc = frappe.get_doc("User", user)
		user_doc.add_roles("Commera Admin")
		frappe.set_user(user)

		self.assertTrue(settings.has_permission("write"))
		self.assertTrue(frappe.has_permission("Style Attribute Variant", "write"))
		with patch.object(frappe, "enqueue") as enqueue, self.assertRaises(frappe.PermissionError):
			settings.publish_all_items()
		enqueue.assert_not_called()
