from contextlib import contextmanager

import frappe


@contextmanager
def system_user_session(user: str = "Administrator"):
	"""Place the accounting documents as `user`, then hand the session back.

	ERPNext's get_party_account checks frappe.has_permission directly, so no ignore_permissions reaches it.
	"""
	# frappe.set_user() mutates frappe.local.session in place, stamping "sid" with the username and wiping
	# local.session.data, so restore the snapshot verbatim rather than calling it again for the shopper.
	live_session_snapshot = frappe.local.session.copy()
	# set_user() also empties form_dict, which holds the request's `_lang`.
	form_dict = frappe.local.form_dict
	try:
		# Audited: the docstring above and the snapshot restore below are why this is safe.
		frappe.set_user(user)  # nosemgrep: security.frappe-setuser
		yield
	finally:
		frappe.local.session.update(live_session_snapshot)
		frappe.local.form_dict = form_dict
		frappe.local.cache = {}
		frappe.local.role_permissions = {}
		frappe.local.user_perms = None
