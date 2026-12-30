# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import cstr, get_fullname, get_user_by_email

from commera.api.store_invite import LOGIN_PATH, get_pending_invitation, needs_password
from commera.checkout.guest import is_guest
from commera.doc_events.user_invitation import JOIN_PAGE, get_invite_brand

no_cache = True


def get_context(context):
	key = cstr(frappe.form_dict.get("key"))
	invitation = get_pending_invitation(key)
	context.brand = get_invite_brand()
	context.title = _("Join {0}").format(context.brand["name"])
	context.login_url = LOGIN_PATH
	context.invite = None
	if not invitation:
		return

	existing_user = get_user_by_email(invitation.email)
	context.invite = {
		"key": key,
		"email": invitation.email,
		"inviter": get_fullname(invitation.invited_by),
	}
	context.needs_login = bool(existing_user) and existing_user != frappe.session.user
	context.needs_name = not existing_user
	context.needs_password = not existing_user and needs_password()
	context.signed_in_as = None if is_guest() else frappe.session.user
	context.login_url = f"/login?redirect-to={quote(f'{JOIN_PAGE}?key={key}', safe='')}"
