import frappe

OAUTH_APP_NAME = "Commera Mobile"
REDIRECT_URI = "commera.mobile://oauth"
OAUTH_CLIENT_FIELDS = {
	"app_name": OAUTH_APP_NAME,
	"scopes": "all openid",
	"redirect_uris": REDIRECT_URI,
	"default_redirect_uri": REDIRECT_URI,
	"grant_type": "Authorization Code",
	"response_type": "Code",
	# Public client: the app keeps no secret and proves itself with PKCE.
	"token_endpoint_auth_method": "None",
}


def get_oauth_client_name() -> str | None:
	# Anyone may register a dynamic client, so only one an admin or this module made counts.
	return frappe.db.get_value("OAuth Client", {"app_name": OAUTH_APP_NAME, "is_dynamic_client": 0})


def ensure_oauth_client():
	name = get_oauth_client_name()
	client = frappe.get_doc("OAuth Client", name) if name else frappe.new_doc("OAuth Client")
	if name and all(client.get(field) == value for field, value in OAUTH_CLIENT_FIELDS.items()):
		return
	client.update(OAUTH_CLIENT_FIELDS)
	client.save(ignore_permissions=True)
