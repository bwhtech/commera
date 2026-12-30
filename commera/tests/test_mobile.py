import frappe
from frappe.tests import IntegrationTestCase

from commera.api.mobile import get_client_id
from commera.platform.phone_app import OAUTH_APP_NAME, ensure_oauth_client


class TestMobileOAuthClient(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.db.delete("OAuth Client", {"app_name": OAUTH_APP_NAME})

	def test_guest_gets_the_one_public_client_the_app_signs_in_with(self):
		ensure_oauth_client()
		ensure_oauth_client()
		self.assertEqual(frappe.db.count("OAuth Client", {"app_name": OAUTH_APP_NAME}), 1)

		frappe.set_user("Guest")
		client_id = get_client_id()["client_id"]
		frappe.set_user("Administrator")

		client = frappe.get_doc("OAuth Client", client_id)
		self.assertEqual(client.redirect_uris, "commera.mobile://oauth")
		self.assertEqual(client.token_endpoint_auth_method, "None")

	def test_repairs_a_client_an_admin_changed(self):
		ensure_oauth_client()
		name = frappe.db.get_value("OAuth Client", {"app_name": OAUTH_APP_NAME})
		frappe.db.set_value("OAuth Client", name, "token_endpoint_auth_method", "Client Secret Basic")

		ensure_oauth_client()

		self.assertEqual(frappe.db.get_value("OAuth Client", name, "token_endpoint_auth_method"), "None")

	def test_ignores_a_later_client_registered_with_the_same_name(self):
		ensure_oauth_client()
		client_id = get_client_id()["client_id"]
		frappe.get_doc(
			{
				"doctype": "OAuth Client",
				"app_name": OAUTH_APP_NAME,
				"redirect_uris": "https://attacker.example/cb",
				"default_redirect_uri": "https://attacker.example/cb",
			}
		).insert(ignore_permissions=True)

		ensure_oauth_client()

		self.assertEqual(get_client_id()["client_id"], client_id)
