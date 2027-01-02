# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from urllib.parse import parse_qs, urlparse

import frappe
from frappe import _
from frappe.core.doctype.user.user import update_password
from frappe.rate_limiter import rate_limit
from frappe.twofactor import should_run_2fa
from frappe.utils import cint, cstr, get_user_by_email, sha256_hash

DASHBOARD_PATH = "/commera"
LOGIN_PATH = f"/login?redirect-to={DASHBOARD_PATH}"


# nosemgrep: guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=20, seconds=60)
def join_store(key: str, password: str | None = None, full_name: str | None = None) -> dict:
	invitation = get_pending_invitation(key, for_update=True)
	if not invitation:
		frappe.throw(_("This link no longer works. Ask the store for a new invite."))

	existing_user = get_user_by_email(invitation.email)
	if existing_user and existing_user != frappe.session.user:
		frappe.throw(_("Log in as {0} to join.").format(invitation.email), frappe.PermissionError)
	full_name = cstr(full_name).strip()
	if not existing_user and not full_name:
		frappe.throw(_("Enter your name."))
	if not existing_user and needs_password() and not password:
		frappe.throw(_("Choose a password."))

	invitation.accept(ignore_permissions=True)
	if existing_user:
		frappe.local.login_manager.login_as(existing_user)
		return {"redirect_to": DASHBOARD_PATH}
	save_name(invitation.user, full_name)
	return {"redirect_to": start_session(invitation.user, password)}


def get_pending_invitation(key: str | None, for_update: bool = False):
	filters = {"key": sha256_hash(key or ""), "status": "Pending", "app_name": "commera"}
	name = frappe.db.get_value("User Invitation", filters, for_update=for_update)
	invitation = frappe.get_doc("User Invitation", name) if name else None
	return invitation if invitation and invitation.is_open() else None


def save_name(user_name: str, full_name: str):
	user = frappe.get_doc("User", user_name)
	first_name, _space, last_name = full_name.partition(" ")
	user.first_name, user.last_name = first_name, last_name.strip()
	user.save(ignore_permissions=True)


def needs_password() -> bool:
	return not cint(frappe.get_system_settings("disable_user_pass_login"))


def start_session(user_name: str, password: str | None) -> str:
	if needs_password():
		reset_link = frappe.get_doc("User", user_name)._reset_password()
		update_password(password, key=parse_qs(urlparse(reset_link).query)["key"][0])
	elif not should_run_2fa(user_name):
		frappe.local.login_manager.login_as(user_name)
	return LOGIN_PATH if should_run_2fa(user_name) else DASHBOARD_PATH
