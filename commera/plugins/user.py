import frappe
from frappe.defaults import set_default
from frappe.permissions import AUTOMATIC_ROLES
from frappe.utils import cstr

PLUGINS_USER = "commera-plugins@commera.local"
# ERPNext strips employee roles from users with no linked Employee, which would re-save on every run.
EXCLUDED_PLUGIN_ROLES = (*AUTOMATIC_ROLES, "Administrator", "Employee", "Employee Self Service")

# Holds the creation time of the account Commera made, so another account under the same email never matches.
MADE_BY_COMMERA_KEY = "commera_plugins_user_creation"
DEFAULTS_PARENT = "__default"


def add_plugin_user(setup_args=None):
	# Frappe counts any System User as its setup wizard done, then skips the country slide and ERPNext fails.
	if not frappe.is_setup_complete():
		return

	desk_roles = frappe.get_all(
		"Role",
		filters={"desk_access": 1, "disabled": 0, "name": ["not in", EXCLUDED_PLUGIN_ROLES]},
		pluck="name",
	)
	if not frappe.db.exists("User", {"email": PLUGINS_USER}):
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
		save_made_by_commera()
		return
	if not is_plugin_user_ready():
		print(f"Plugins are paused: {PLUGINS_USER} is turned off, or Commera did not make this account.")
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


def is_plugin_user_ready() -> bool:
	"""False once staff turn the account off or take its roles away, which pauses every plugin."""
	user = frappe.db.get_value("User", PLUGINS_USER, ["enabled", "user_type"], as_dict=True)
	return bool(user and user.enabled and user.user_type == "System User" and is_made_by_commera())


def is_made_by_commera() -> bool:
	# Read from the database: a rolled back insert would leave its value in the cache of defaults.
	saved_creation = frappe.db.get_value("DefaultValue", get_marker_filters(), "defvalue")
	return bool(saved_creation) and saved_creation == get_creation()


def save_made_by_commera():
	set_default(MADE_BY_COMMERA_KEY, get_creation(), DEFAULTS_PARENT)


def get_marker_filters() -> dict:
	return {"parent": DEFAULTS_PARENT, "defkey": MADE_BY_COMMERA_KEY}


def get_creation() -> str:
	return cstr(frappe.db.get_value("User", PLUGINS_USER, "creation"))
