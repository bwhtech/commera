import frappe

from commera.plugins.user import PLUGINS_USER, is_made_by_commera, save_made_by_commera


def execute():
	if not frappe.db.exists("User", {"email": PLUGINS_USER}) or is_made_by_commera():
		return
	if is_untouched_plugin_user():
		save_made_by_commera()
		return
	frappe.log_error(
		title="Commera: plugins are paused",
		message=(
			f"The account {PLUGINS_USER} does not look like the one Commera makes for plugins: someone signed up "
			"with it, signed in to it, or set a password on it. Plugins, webhooks, and push notifications wait "
			"until Commera has its own account. Check who uses this account, delete it, and run migrate."
		),
	)


def is_untouched_plugin_user() -> bool:
	"""Commera makes this account during install, setup, or migrate, and nobody ever signs in to it."""
	user = frappe.db.get_value("User", PLUGINS_USER, ["first_name", "owner", "last_login"], as_dict=True)
	return bool(
		user
		and user.first_name == "Commera Plugins"
		and user.owner not in ("Guest", PLUGINS_USER)
		and not user.last_login
		and not has_password()
	)


def has_password() -> bool:
	auth = frappe.qb.Table("__Auth")
	query = frappe.qb.from_(auth).select(auth.name)
	query = query.where(
		(auth.doctype == "User") & (auth.name == PLUGINS_USER) & (auth.fieldname == "password")
	)
	return bool(query.run())
