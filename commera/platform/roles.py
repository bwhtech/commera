import frappe
from frappe.apps import DESK_APP_PATTERN
from frappe.core.doctype.doctype.doctype import clear_permissions_cache, validate_permissions_for_doctype
from frappe.permissions import reset_perms, setup_custom_perms

COMMERA_ADMIN = "Commera Admin"
COMMERA_USER = "Commera User"

# A Custom DocPerm row replaces all of a doctype's own DocPerm rows, so Commera's own doctypes grant
# Commera Admin in their doctype JSON instead.
ADMIN_PERMISSIONS = {
	"Item": ("read", "write", "create", "delete"),
	"Item Group": ("read", "write", "create"),
	"Item Attribute": ("read", "write", "create"),
	"Item Price": ("read", "write", "create"),
	"Address": ("read",),
	"Brand": ("read",),
	"Customer": ("read", "write"),
	"Customer Group": ("read",),
	"Email Template": ("read",),
	"Quotation": ("read", "write", "create", "submit", "cancel", "amend"),
	"Sales Order": ("read", "write", "submit"),
	"Delivery Note": ("read", "write", "create", "submit", "cancel", "delete"),
	"Sales Invoice": ("read",),
	"Payment Entry": ("read",),
	"Stock Entry": ("read", "write", "create", "submit"),
	"Stock Ledger Entry": ("read",),
	"Bin": ("read",),
	"Warehouse": ("read",),
	"Automation Flow": ("read", "write", "create", "delete"),
	"Automation Run": ("read",),
}


def add_commera_roles():
	for role in (COMMERA_ADMIN, COMMERA_USER):
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)

	for doctype, permission_types in ADMIN_PERMISSIONS.items():
		add_admin_permission(doctype, permission_types)


def add_admin_permission(doctype: str, permission_types: tuple[str, ...]):
	setup_custom_perms(doctype)
	if frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": COMMERA_ADMIN, "permlevel": 0}):
		return

	frappe.get_doc(
		{
			"doctype": "Custom DocPerm",
			"parent": doctype,
			"parenttype": "DocType",
			"parentfield": "permissions",
			"role": COMMERA_ADMIN,
			"permlevel": 0,
			**dict.fromkeys(permission_types, 1),
		}
	).insert(ignore_permissions=True)
	validate_permissions_for_doctype(doctype)


def remove_commera_permissions():
	"""Uninstall: drop Commera's Custom DocPerm rows. A doctype left with an exact copy of its own
	rules goes back to them, so a merchant's changes stay."""
	from commera.patches.drop_commera_custom_docperms import get_rules

	roles = (COMMERA_ADMIN, COMMERA_USER)
	doctypes = frappe.get_all(
		"Custom DocPerm", filters={"role": ("in", roles)}, pluck="parent", distinct=True
	)
	frappe.db.delete("Custom DocPerm", {"role": ("in", roles)})
	for doctype in doctypes:
		if get_rules("Custom DocPerm", doctype) == get_rules("DocPerm", doctype):
			reset_perms(doctype)
		clear_permissions_cache(doctype)


def has_app_permission(user: str | None = None) -> bool:
	user = user or frappe.session.user
	if frappe.get_cached_value("User", user, "user_type") != "System User":
		return False
	return bool({COMMERA_ADMIN, COMMERA_USER, "System Manager"} & set(frappe.get_roles(user)))


def is_commera_admin(user: str | None = None) -> bool:
	return bool({COMMERA_ADMIN, "System Manager"} & set(frappe.get_roles(user)))


def is_commera_user_only(user: str | None = None) -> bool:
	roles = set(frappe.get_roles(user))
	return COMMERA_USER in roles and not {COMMERA_ADMIN, "System Manager"} & roles


def is_store_staff_only(user: str | None = None) -> bool:
	"""Staff who run the store but not the site."""
	roles = set(frappe.get_roles(user))
	return bool({COMMERA_ADMIN, COMMERA_USER} & roles) and "System Manager" not in roles


def save_commera_default_app(login_manager):
	user = login_manager.user
	if is_commera_user_only(user) and frappe.db.get_value("User", user, "default_app") != "commera":
		frappe.db.set_value("User", user, "default_app", "commera")


def redirect_commera_users_from_desk(context):
	request = getattr(frappe.local, "request", None)
	if request and DESK_APP_PATTERN.match(request.path) and is_commera_user_only():
		frappe.redirect("/commera")
