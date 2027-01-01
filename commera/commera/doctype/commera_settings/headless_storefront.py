import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cstr, validate_url

from commera.customers.sign_in import SHOPPER_ROLE, is_shopper_account
from commera.platform.oauth import end_sign_ins

OAUTH_APP_NAME = "Commera Storefront"
OAUTH_CALLBACK_PATH = "/account/authorize"


class HeadlessOAuthClient(Document):
	def user_has_allowed_role(self, user: str | None = None) -> bool:
		"""The storefront gets a token without a consent screen, so only a shopper may sign in to it."""
		if self.name == get_saved_client() and not is_shopper_account(user or frappe.session.user):
			return False
		return super().user_has_allowed_role(*([user] if user else []))


def get_saved_client() -> str | None:
	return frappe.db.get_single_value("Commera Settings", "headless_oauth_client", cache=False)


def sync_headless_oauth_client(settings) -> None:
	"""Point the storefront's OAuth client at its URL. An empty URL deletes the client."""
	# A read-only field still arrives from the browser, so the client is always the one saved here before.
	settings.headless_oauth_client = get_saved_client()
	url = cstr(settings.headless_storefront_url).strip().rstrip("/")
	if not url:
		remove_oauth_client(settings)
		return
	if not validate_url(url, valid_schemes=("http", "https")):
		frappe.throw(_("Enter the storefront URL with http:// or https://."))

	settings.headless_storefront_url = url
	client = get_oauth_client(settings.headless_oauth_client)
	redirect_uri = f"{url}{OAUTH_CALLBACK_PATH}"
	if not client.is_new() and client.default_redirect_uri != redirect_uri:
		client.client_secret = frappe.generate_hash()
		end_sign_ins(client.name)
	client.update(
		{
			"app_name": OAUTH_APP_NAME,
			"redirect_uris": redirect_uri,
			"default_redirect_uri": redirect_uri,
			"scopes": "openid all",
			"grant_type": "Authorization Code",
			"response_type": "Code",
			"skip_authorization": 1,
			"token_endpoint_auth_method": "Client Secret Post",
		}
	)
	if [row.role for row in client.allowed_roles] != [SHOPPER_ROLE]:
		client.set("allowed_roles", [{"role": SHOPPER_ROLE}])
	client.save(ignore_permissions=True)
	settings.headless_oauth_client = client.name


def get_oauth_client(name: str | None):
	if name and frappe.db.exists("OAuth Client", name):
		return frappe.get_doc("OAuth Client", name)
	return frappe.new_doc("OAuth Client")


def remove_oauth_client(settings) -> None:
	client = settings.headless_oauth_client
	if not client:
		return
	settings.headless_oauth_client = None
	end_sign_ins(client)
	# The saved settings still link to the client until this save ends.
	frappe.delete_doc("OAuth Client", client, ignore_permissions=True, force=True)
