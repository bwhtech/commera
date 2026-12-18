from pathlib import Path

import frappe
from frappe.model.rename_doc import get_link_fields, update_link_field_values

from commera.webshop_migration import release_payment_gateways_module

OLD_MODULE = "Payment Gateways"
MODULE = "Commera Payment Gateways"


def execute():
	doctypes = get_module_doctypes()
	if frappe.db.exists("DocType", {"module": OLD_MODULE, "name": ["in", doctypes]}):
		move_doctypes(doctypes)
	release_payment_gateways_module()
	frappe.clear_cache()
	frappe.setup_module_map(include_all_apps=False)


def move_doctypes(doctypes: list[str]):
	if not frappe.db.exists("Module Def", MODULE):
		frappe.get_doc({"doctype": "Module Def", "module_name": MODULE, "app_name": "commera"}).insert(
			ignore_permissions=True
		)
	if frappe.db.exists("DocType", {"module": OLD_MODULE, "name": ["not in", doctypes]}):
		doctype = frappe.qb.DocType("DocType")
		frappe.qb.update(doctype).set(doctype.module, MODULE).where(doctype.name.isin(doctypes)).run()
	else:
		update_link_field_values(get_link_fields("Module Def"), OLD_MODULE, MODULE, "Module Def")


def get_module_doctypes() -> list[str]:
	folder = Path(frappe.get_app_path("commera", "commera_payment_gateways", "doctype"))
	return [
		frappe.get_file_json(str(path))["name"]
		for path in folder.glob("*/*.json")
		if path.stem == path.parent.name
	]
