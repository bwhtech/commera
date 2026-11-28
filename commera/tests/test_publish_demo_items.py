from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.catalog import create_product
from commera.publish_demo_items import publish_all_demo_items
from commera.tests.test_admin_orders import ITEM_GROUP


class TestPublishDemoItems(IntegrationTestCase):
	def test_publishes_products_without_webshop(self):
		self.assertFalse(frappe.db.exists("DocType", "Website Item"))
		item_template = create_product(
			title=f"ZZ Publish Product {frappe.generate_hash(length=6)}", collection=ITEM_GROUP, price=100
		)["name"]
		product = frappe.db.get_value("Style Attribute Variant", {"item_style": item_template}, "name")
		frappe.db.set_value("Style Attribute Variant", product, "is_published", 0)

		with patch.object(frappe.db, "commit"), patch.object(frappe, "clear_cache"):
			publish_all_demo_items()

		self.assertEqual(frappe.db.get_value("Style Attribute Variant", product, "is_published"), 1)
