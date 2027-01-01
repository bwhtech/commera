import frappe

SIGN_IN_DOCTYPES = ("OAuth Bearer Token", "OAuth Authorization Code")


def end_sign_ins(client: str, **filters):
	"""Delete the tokens and codes an OAuth client holds, so it has to ask each person to sign in again."""
	for doctype in SIGN_IN_DOCTYPES:
		frappe.db.delete(doctype, {"client": client, **filters})
