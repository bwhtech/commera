import frappe

from commera.platform.oauth import end_sign_ins
from commera.platform.roles import COMMERA_ADMIN, COMMERA_USER

NO_ACCESS, LIMITED_ACCESS, ADMIN_ACCESS = range(3)


def on_user_update(user, method: str | None = None):
	before = user.get_doc_before_save()
	if not before:
		return
	if before.user_type != "System User" and user.user_type == "System User":
		end_headless_sign_ins(user.name)
	had_access, has_access = get_access(before), get_access(user)
	if has_access < had_access:
		end_lost_access(user, had_access, has_access)


def on_user_trash(user, method: str | None = None):
	end_lost_access(user, ADMIN_ACCESS, NO_ACCESS)


def get_access(user) -> int:
	if not user.enabled or user.user_type != "System User":
		return NO_ACCESS
	roles = {row.role for row in user.roles}
	if roles & {COMMERA_ADMIN, "System Manager"}:
		return ADMIN_ACCESS
	return LIMITED_ACCESS if COMMERA_USER in roles else NO_ACCESS


def end_lost_access(user, had_access: int, has_access: int):
	cancel_store_invites(email=user.email)
	if had_access == ADMIN_ACCESS:
		cancel_store_invites(invited_by=user.name)
	if has_access == NO_ACCESS:
		frappe.db.delete("Commera Push Device", {"user": user.name})


def cancel_store_invites(**filters):
	"""Quietly, so a mail server that is down never keeps someone's access alive."""
	frappe.db.set_value(
		"User Invitation", {"app_name": "commera", "status": "Pending", **filters}, "status", "Cancelled"
	)


def end_headless_sign_ins(user: str):
	client = frappe.db.get_single_value("Commera Settings", "headless_oauth_client", cache=False)
	if client:
		end_sign_ins(client, user=user)
