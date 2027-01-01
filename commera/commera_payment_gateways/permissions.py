import frappe

CHANGE_PERMISSIONS = ("create", "write", "delete")


def has_permission(doc, ptype=None, user=None, debug=False) -> bool:
	"""The gateway owns payment requests and refunds, so staff never change them by hand. Checked here
	as well as in the doctype, because a site that customised these rights keeps its own rows."""
	return ptype not in CHANGE_PERMISSIONS or "System Manager" in frappe.get_roles(user)
