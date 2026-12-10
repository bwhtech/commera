import frappe
from frappe.tests import IntegrationTestCase

from commera.patches import rename_payment_gateways_module as patch

DOCTYPES = ("Gateway Payment Request", "Gateway Refund", "Payment Gateway Profile")


class TestRenamePaymentGatewaysModule(IntegrationTestCase):
	def put_back_the_old_module(self, app="commera"):
		frappe.get_doc({"doctype": "Module Def", "module_name": patch.OLD_MODULE, "app_name": app}).insert(
			ignore_permissions=True, ignore_if_duplicate=True
		)
		if app == "commera":
			for doctype in DOCTYPES:
				frappe.db.set_value("DocType", doctype, "module", patch.OLD_MODULE)

	def test_the_doctypes_move_to_commera_payments(self):
		self.put_back_the_old_module()

		patch.execute()

		self.assertFalse(frappe.db.exists("Module Def", patch.OLD_MODULE))
		self.assertEqual(frappe.db.get_value("Module Def", patch.MODULE, "app_name"), "commera")
		for doctype in DOCTYPES:
			self.assertEqual(frappe.db.get_value("DocType", doctype, "module"), patch.MODULE, doctype)

	def test_another_apps_payment_gateways_module_is_left_alone(self):
		self.put_back_the_old_module(app="payments")

		patch.execute()

		self.assertEqual(frappe.db.get_value("Module Def", patch.OLD_MODULE, "app_name"), "payments")
		frappe.db.delete("Module Def", patch.OLD_MODULE)
