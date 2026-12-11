import frappe
from frappe.model.rename_doc import get_link_fields, update_link_field_values

OLD_MODULE = "Payment Gateways"
MODULE = "Commera Payments"


def execute():
	"""The module was called "Payment Gateways", the same as a module of frappe/payments, so the two apps
	could not share a bench (#635). Move Commera's DocTypes to "Commera Payments". A "Payment Gateways"
	Module Def that belongs to another app is left alone."""
	if frappe.db.get_value("Module Def", OLD_MODULE, "app_name") != "commera":
		return

	if not frappe.db.exists("Module Def", MODULE):
		frappe.get_doc({"doctype": "Module Def", "module_name": MODULE, "app_name": "commera"}).insert(
			ignore_permissions=True
		)
	update_link_field_values(get_link_fields("Module Def"), OLD_MODULE, MODULE, "Module Def")
	frappe.db.delete("Module Def", OLD_MODULE)
	frappe.clear_cache()
	frappe.setup_module_map(include_all_apps=False)
