import frappe
from frappe.model.rename_doc import get_link_fields, rename_doc, update_link_field_values

MODULE = "Commera"
OLD_MODULES = ("Ls Shop", "Lifestyle Shop Ecommerce", "Commera Ecommerce")
OLD_SIDEBAR = "Commera Ecommerce"
OLD_METHOD_PATH = "commera.commera_ecommerce."
METHOD_PATH = "commera.commera."


def execute():
	old_modules = frappe.get_all("Module Def", filters={"name": ["in", OLD_MODULES]}, pluck="name")
	if not old_modules:
		return

	if not frappe.db.exists("Module Def", MODULE):
		frappe.get_doc({"doctype": "Module Def", "module_name": MODULE, "app_name": "commera"}).insert(
			ignore_permissions=True
		)

	move_blocked_modules()
	move_scheduled_jobs()
	for old_module in old_modules:
		update_link_field_values(get_link_fields("Module Def"), old_module, MODULE, "Module Def")
		frappe.db.delete("Module Def", old_module)

	frappe.clear_cache()
	frappe.setup_module_map(include_all_apps=False)
	rename_sidebar()


def move_blocked_modules():
	frappe.db.delete("Block Module", {"module": MODULE})
	for old_module in ("Lifestyle Shop Ecommerce", "Commera Ecommerce"):
		frappe.db.set_value("Block Module", {"module": old_module}, "module", MODULE, update_modified=False)


def move_scheduled_jobs():
	jobs = frappe.get_all(
		"Scheduled Job Type",
		filters={"method": ["like", f"{OLD_METHOD_PATH}%"]},
		fields=["name", "method"],
	)
	for job in jobs:
		method = job.method.replace(OLD_METHOD_PATH, METHOD_PATH, 1)
		frappe.db.set_value("Scheduled Job Type", job.name, "method", method, update_modified=False)


def rename_sidebar():
	if not (frappe.db.table_exists("Sidebar") and frappe.db.table_exists("Dock")):
		return
	if frappe.db.exists("Sidebar", OLD_SIDEBAR) and not frappe.db.exists("Sidebar", MODULE):
		rename_doc(
			"Sidebar", OLD_SIDEBAR, MODULE, ignore_permissions=True, show_alert=False, rebuild_search=False
		)
