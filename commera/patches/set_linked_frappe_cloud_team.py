import frappe

from commera.cloud.link import get_frappe_cloud_team


def execute():
	team = get_frappe_cloud_team()
	if not team or not frappe.db.exists("DocType", "Commera Cloud Settings"):
		return
	settings = frappe.get_single("Commera Cloud Settings")
	if not settings.disabled and settings.site_key_value and not settings.linked_fc_team:
		frappe.db.set_single_value("Commera Cloud Settings", "linked_fc_team", team)
