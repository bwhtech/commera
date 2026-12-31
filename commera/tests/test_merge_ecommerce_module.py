import frappe
from frappe.tests import IntegrationTestCase

from commera.patches import merge_ecommerce_module_into_commera as patch_module

OLD_MODULE = "Commera Ecommerce"


class TestMergeEcommerceModule(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.db.rollback)

	def add_old_module(self):
		frappe.get_doc(
			{"doctype": "Module Def", "module_name": OLD_MODULE, "app_name": "commera"}
		).db_insert()

	def add_module_profile(self, name: str, module: str):
		frappe.get_doc({"doctype": "Module Profile", "module_profile_name": name}).insert()
		frappe.get_doc(
			{
				"doctype": "Block Module",
				"parent": name,
				"parenttype": "Module Profile",
				"parentfield": "block_modules",
				"module": module,
			}
		).db_insert()

	def test_records_move_to_commera_and_the_old_module_goes(self):
		self.add_old_module()
		frappe.db.set_value("DocType", "Commera Cart", "module", OLD_MODULE)

		patch_module.execute()

		self.assertFalse(frappe.db.exists("Module Def", OLD_MODULE))
		self.assertEqual(frappe.db.get_value("DocType", "Commera Cart", "module"), "Commera")

	def test_only_users_who_hid_the_ecommerce_module_keep_it_hidden(self):
		self.add_old_module()
		self.add_module_profile("Hid Ecommerce", OLD_MODULE)
		self.add_module_profile("Hid Empty Commera", "Commera")

		patch_module.execute()

		self.assertEqual(
			frappe.get_all("Block Module", filters={"module": "Commera"}, pluck="parent"), ["Hid Ecommerce"]
		)

	def test_a_second_run_keeps_modules_hidden_since(self):
		self.add_module_profile("Hid Commera", "Commera")

		patch_module.execute()

		self.assertTrue(frappe.db.exists("Block Module", {"parent": "Hid Commera", "module": "Commera"}))

	def test_a_stopped_scheduled_job_stays_stopped(self):
		self.add_old_module()
		method = "doctype.commera_cart.commera_cart.delete_abandoned_guest_carts"
		job = frappe.db.get_value("Scheduled Job Type", {"method": f"commera.commera.{method}"})
		frappe.db.set_value(
			"Scheduled Job Type", job, {"method": f"commera.commera_ecommerce.{method}", "stopped": 1}
		)

		patch_module.execute()

		self.assertEqual(
			frappe.db.get_value("Scheduled Job Type", job, ["method", "stopped"]),
			(f"commera.commera.{method}", 1),
		)
