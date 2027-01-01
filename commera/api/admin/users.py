# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.core.api.user_invitation import cancel_invitation, invite_by_email, resend_invitation
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.utils import get_user_by_email, validate_email_address

from commera.platform.roles import COMMERA_ADMIN, COMMERA_USER, is_commera_admin
from commera.platform.staff_access import cancel_store_invites
from commera.plugins.user import PLUGINS_USER

SYSTEM_MANAGER = "System Manager"
COMMERA_ROLES = (COMMERA_ADMIN, COMMERA_USER)


@frappe.whitelist(methods=["GET"])
def get_users() -> dict:
	check_can_manage_users()
	return {
		"members": get_members(),
		"invites": get_pending_invites(),
		"can_send_email": bool(EmailAccount.find_outgoing()),
	}


@frappe.whitelist(methods=["POST"])
def add_users(emails: list[str]) -> list[dict]:
	check_can_manage_users()
	emails = [validate_email_address(email, throw=True).lower() for email in emails]
	user_by_email = {email: get_user_by_email(email) for email in emails}
	strangers = [email for email, user in user_by_email.items() if not user]
	if strangers and not EmailAccount.find_outgoing():
		frappe.throw(
			_("Set up an outgoing email account to invite people who do not have an account yet: {0}").format(
				", ".join(strangers)
			)
		)

	outcomes = [add_existing_user(user, email) for email, user in user_by_email.items() if user]
	return outcomes + [invite_stranger(email) for email in strangers]


@frappe.whitelist(methods=["POST"])
def remove_users(users: list[str]) -> None:
	check_can_manage_users()
	for user in get_manageable_users(users):
		set_dashboard_access(user, False)


@frappe.whitelist(methods=["POST"])
def resend_invite(name: str) -> None:
	check_can_manage_users()
	invitation = frappe.get_doc("User Invitation", name)
	if is_dead_invite(invitation):
		invite_stranger(invitation.email)
		return
	resend_invitation(name=name, app_name="commera")


@frappe.whitelist(methods=["POST"])
def retract_invite(name: str) -> None:
	check_can_manage_users()
	cancel_invitation(name=name, app_name="commera")


def check_can_manage_users():
	if not is_commera_admin():
		frappe.throw(_("Only a store admin can manage users."), frappe.PermissionError)


def get_members() -> list[dict]:
	roles_by_user = {}
	for row in frappe.get_all(
		"Has Role",
		filters={"parenttype": "User", "role": ("in", (SYSTEM_MANAGER, *COMMERA_ROLES))},
		fields=["parent", "role"],
	):
		roles_by_user.setdefault(row.parent, set()).add(row.role)

	hidden_users = {*frappe.STANDARD_USERS, PLUGINS_USER}
	users = frappe.get_all(
		"User",
		filters={"enabled": 1, "name": ("in", list(roles_by_user.keys() - hidden_users) or [""])},
		fields=["name", "email", "full_name", "user_image"],
		order_by="full_name asc",
	)
	return [{**user, "is_system_manager": SYSTEM_MANAGER in roles_by_user[user.name]} for user in users]


def get_pending_invites() -> list[dict]:
	return frappe.get_all(
		"User Invitation",
		filters={"status": "Pending", "app_name": "commera"},
		fields=["name", "email"],
		order_by="creation desc",
	)


def add_existing_user(user_name: str, email: str) -> dict:
	user = frappe.get_doc("User", user_name)
	if not user.enabled:
		frappe.throw(_("The account for {0} is disabled. Enable it in ERPNext first.").format(email))
	cancel_store_invites(email=email)
	if is_commera_admin(user_name):
		return {"email": email, "full_name": user.full_name, "status": "already_added"}

	set_dashboard_access(user, True)
	return {"email": email, "full_name": user.full_name, "status": "added"}


def is_dead_invite(invitation) -> bool:
	return invitation.app_name == "commera" and invitation.status == "Pending" and not invitation.is_open()


def cancel_dead_invite(email: str):
	"""A pending invite whose link stopped working would still block a new one."""
	filters = {"email": email, "app_name": "commera", "status": "Pending"}
	name = frappe.db.get_value("User Invitation", filters)
	if name and is_dead_invite(frappe.get_doc("User Invitation", name)):
		cancel_store_invites(email=email)


def invite_stranger(email: str) -> dict:
	cancel_dead_invite(email)
	result = invite_by_email(
		emails=email, roles=[COMMERA_ADMIN], redirect_to_path="/commera", app_name="commera"
	)
	status = "invited" if email in result["invited_emails"] else "already_invited"
	return {"email": email, "full_name": "", "status": status}


def get_manageable_users(user_names: list[str]) -> list:
	manageable = {member["name"] for member in get_members() if not member["is_system_manager"]}
	for user_name in user_names:
		if user_name == frappe.session.user:
			frappe.throw(_("You cannot change your own access."), frappe.PermissionError)
		if user_name not in manageable:
			full_name = frappe.utils.get_fullname(user_name)
			frappe.throw(_("You cannot change access for {0}.").format(full_name), frappe.PermissionError)
	return [frappe.get_doc("User", user_name) for user_name in user_names]


def set_dashboard_access(user, has_access: bool):
	if user.role_profiles:
		frappe.throw(
			_("{0} gets their role from a Role Profile. Change it in ERPNext.").format(
				user.full_name or user.name
			)
		)
	user.set("roles", [row for row in user.roles if row.role not in COMMERA_ROLES])
	if has_access:
		user.append_roles(COMMERA_ADMIN)
	user.save(ignore_permissions=True)
