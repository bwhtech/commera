import frappe
from frappe.permissions import AUTOMATIC_ROLES

PLUGINS_USER = "commera-plugins@commera.local"
# ERPNext strips employee roles from users with no linked Employee, which would re-save on every run.
EXCLUDED_PLUGIN_ROLES = (*AUTOMATIC_ROLES, "Administrator", "Employee", "Employee Self Service")


def add_plugin_user(setup_args=None):
	# Frappe counts any System User as its setup wizard done, then skips the country slide and ERPNext fails.
	if not frappe.is_setup_complete():
		return

	desk_roles = frappe.get_all(
		"Role",
		filters={"desk_access": 1, "disabled": 0, "name": ["not in", EXCLUDED_PLUGIN_ROLES]},
		pluck="name",
	)
	if not frappe.db.exists("User", PLUGINS_USER):
		user = frappe.new_doc("User")
		user.update(
			{
				"email": PLUGINS_USER,
				"first_name": "Commera Plugins",
				"user_type": "System User",
				"enabled": 1,
				"send_welcome_email": 0,
			}
		)
		user.append_roles(*desk_roles)
		user.insert(ignore_permissions=True, set_name=PLUGINS_USER)
		return

	existing_roles = frappe.get_all(
		"Has Role", filters={"parent": PLUGINS_USER, "parenttype": "User"}, pluck="role"
	)
	missing_roles = set(desk_roles) - set(existing_roles)
	if missing_roles:
		user = frappe.get_doc("User", PLUGINS_USER)
		# Setup and migrate hooks can run under the store owner without full User write rights.
		user.flags.ignore_permissions = True
		user.add_roles(*missing_roles)


def get_permission_query_conditions(user: str | None = None) -> str:
	if (user or frappe.session.user) == "Administrator":
		return ""
	return f"`tabUser`.name != {frappe.db.escape(PLUGINS_USER)}"
