import frappe

OAUTH_APP_NAME = "Commera Mobile"
# The URL scheme built into the phone app, not a Python path.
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
	"skip_authorization": 0,
}


def get_oauth_client_name() -> str | None:
	# Anyone can register a client with this name. Only ours is made by install or migrate.
	return frappe.db.get_value(
		"OAuth Client", {"app_name": OAUTH_APP_NAME, "owner": "Administrator"}, order_by="creation asc"
	)


def ensure_oauth_client():
	name = get_oauth_client_name()
	client = frappe.get_doc("OAuth Client", name) if name else frappe.new_doc("OAuth Client")
	if name and all(client.get(field) == value for field, value in OAUTH_CLIENT_FIELDS.items()):
		return
	client.update(OAUTH_CLIENT_FIELDS)
	client.save(ignore_permissions=True)
