import frappe

from commera.platform.roles import COMMERA_ADMIN, add_commera_roles
from commera.plugins.user import PLUGINS_USER

HIDDEN_USERS = ("Administrator", "Guest", PLUGINS_USER)


def execute():
	"""The dashboard was open to everyone who can write Items. A System Manager keeps full access. The others
	may be catalog staff or a sync account, so a System Manager adds them back under Settings, Users."""
	add_commera_roles()
	staff = get_staff()
	item_writers = {user for user in staff if frappe.has_permission("Item", "write", user=user)}
	admins = get_store_admins(staff, item_writers)
	for user in admins - get_users_with_role(COMMERA_ADMIN):
		add_admin_role(user)
	log_people_to_review(sorted(item_writers - admins - get_users_with_role(COMMERA_ADMIN)))


def get_staff() -> set[str]:
	return set(
		frappe.get_all(
			"User",
			filters={"enabled": 1, "user_type": "System User", "name": ["not in", HIDDEN_USERS]},
			pluck="name",
		)
	)


def get_store_admins(staff: set[str], item_writers: set[str]) -> set[str]:
	if managers := staff & get_users_with_role("System Manager"):
		return item_writers & managers
	# With no System Manager nobody could add people back, so those who run the store settings stay in.
	return {user for user in item_writers if frappe.has_permission("Commera Settings", "write", user=user)}


def get_users_with_role(role: str) -> set[str]:
	return set(frappe.get_all("Has Role", filters={"role": role, "parenttype": "User"}, pluck="parent"))


def add_admin_role(user: str):
	frappe.get_doc(
		{
			"doctype": "Has Role",
			"parent": user,
			"parenttype": "User",
			"parentfield": "roles",
			"role": COMMERA_ADMIN,
		}
	).insert(ignore_permissions=True)
	frappe.clear_cache(user=user)


def log_people_to_review(users: list[str]):
	if not users:
		return
	emails = frappe.get_all("User", filters={"name": ["in", users]}, pluck="email", order_by="email")
	frappe.log_error(
		title="Commera: people who lost the store dashboard",
		message=(
			"The dashboard now needs the Commera Admin or Commera User role. These people can write Items but "
			"have neither role. Add the ones who run the store under Settings, Users in the Commera dashboard:\n"
			+ "\n".join(emails)
		),
	)
