from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from commera.patches import rename_payment_gateways_module as patch

OTHER_DOCTYPE = "Note"


class TestRenamePaymentGatewaysModule(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.db.rollback)
		self.doctypes = patch.get_module_doctypes()
		# In developer mode, Frappe writes a new module into its app's folder, and payments is not installed.
		self.enterContext(mock.patch.dict(frappe.conf, {"developer_mode": 0}))
		# A bench with frappe/payments installed already files its doctypes under the old name.
		doctype = frappe.qb.DocType("DocType")
		frappe.qb.update(doctype).set(doctype.module, "Core").where(doctype.module == patch.OLD_MODULE).run()
		frappe.db.delete("Module Def", patch.OLD_MODULE)

	def file_under_old_module(self, *doctypes):
		frappe.get_doc(
			{"doctype": "Module Def", "module_name": patch.OLD_MODULE, "app_name": "commera"}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)
		for doctype in doctypes:
			frappe.db.set_value("DocType", doctype, "module", patch.OLD_MODULE)

	def assert_commera_doctypes_moved(self):
		for doctype in self.doctypes:
			self.assertEqual(frappe.db.get_value("DocType", doctype, "module"), patch.MODULE, doctype)
		self.assertEqual(frappe.db.get_value("Module Def", patch.MODULE, "app_name"), "commera")

	def test_every_payment_doctype_is_found(self):
		self.assertIn("Gateway Payment Request", self.doctypes)
		self.assertIn("Mpesa Gateway Settings", self.doctypes)

	def test_a_commera_store_moves_to_the_new_module_and_drops_the_old_one(self):
		self.file_under_old_module(*self.doctypes)

		patch.execute()

		self.assert_commera_doctypes_moved()
		self.assertFalse(frappe.db.exists("Module Def", patch.OLD_MODULE))

	def test_a_former_webshop_site_hands_the_old_module_back_to_payments(self):
		self.file_under_old_module(*self.doctypes, OTHER_DOCTYPE)

		patch.execute()

		self.assert_commera_doctypes_moved()
		self.assertEqual(frappe.db.get_value("DocType", OTHER_DOCTYPE, "module"), patch.OLD_MODULE)
		self.assertEqual(frappe.db.get_value("Module Def", patch.OLD_MODULE, "app_name"), "payments")

	def test_a_module_left_claimed_by_commera_goes_back_to_payments(self):
		self.file_under_old_module(OTHER_DOCTYPE)

		patch.execute()

		self.assertEqual(frappe.db.get_value("Module Def", patch.OLD_MODULE, "app_name"), "payments")

	def test_an_empty_module_left_claimed_by_commera_is_dropped(self):
		self.file_under_old_module()

		patch.execute()

		self.assertFalse(frappe.db.exists("Module Def", patch.OLD_MODULE))

	def test_a_store_already_on_the_new_module_is_left_alone(self):
		frappe.get_doc(
			{"doctype": "Module Def", "module_name": patch.OLD_MODULE, "app_name": "payments"}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)

		patch.execute()

		self.assert_commera_doctypes_moved()
		self.assertEqual(frappe.db.get_value("Module Def", patch.OLD_MODULE, "app_name"), "payments")
