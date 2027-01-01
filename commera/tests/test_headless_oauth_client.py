from unittest.mock import patch

import frappe
from frappe.oauth import OAuthWebRequestValidator
from frappe.tests import IntegrationTestCase

from commera.api.storefront.auth import sign_in_at_checkout, sign_up
from commera.customers.one_time_codes import get_otp_key
from commera.customers.sign_in import CHECKOUT, SIGNUP
from commera.patches import end_old_headless_storefront_access


class TestHeadlessOAuthClient(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)

	def save_storefront_url(self, url: str | None):
		settings = frappe.get_doc("Commera Settings")
		settings.headless_storefront_url = url
		settings.save(ignore_permissions=True)
		return settings

	def test_a_storefront_url_sets_up_a_client_that_signs_shoppers_in(self):
		settings = self.save_storefront_url("https://shop.example.com/")

		client = frappe.get_doc("OAuth Client", settings.headless_oauth_client)
		self.assertEqual(settings.headless_storefront_url, "https://shop.example.com")
		self.assertEqual(client.redirect_uris, "https://shop.example.com/account/authorize")
		self.assertEqual(client.default_redirect_uri, client.redirect_uris)
		self.assertEqual(
			(client.app_name, client.grant_type, client.response_type, client.skip_authorization),
			("Commera Storefront", "Authorization Code", "Code", 1),
		)
		self.assertEqual(client.token_endpoint_auth_method, "Client Secret Post")
		self.assertEqual([row.role for row in client.allowed_roles], ["Customer"])
		self.assertTrue(client.client_secret)

	def sign_in(self, client: str, user: str = "Administrator") -> str:
		token = frappe.get_doc(
			{
				"doctype": "OAuth Bearer Token",
				"client": client,
				"user": user,
				"scopes": "openid all",
				"access_token": frappe.generate_hash(),
				"refresh_token": frappe.generate_hash(),
				"expires_in": 3600,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "OAuth Authorization Code",
				"client": client,
				"user": user,
				"scopes": "openid all",
				"authorization_code": frappe.generate_hash(),
			}
		).insert(ignore_permissions=True)
		return token.name

	def count_sign_ins(self, client: str, **filters) -> tuple[int, int]:
		return tuple(
			frappe.db.count(doctype, {"client": client, **filters})
			for doctype in ("OAuth Bearer Token", "OAuth Authorization Code")
		)

	def test_a_new_url_moves_the_same_client_and_ends_the_old_sign_ins(self):
		first = self.save_storefront_url("https://old.example.com").headless_oauth_client
		secret = frappe.db.get_value("OAuth Client", first, "client_secret")
		self.sign_in(first)
		self.save_storefront_url("https://old.example.com/")
		self.assertEqual(frappe.db.get_value("OAuth Client", first, "client_secret"), secret)
		self.assertEqual(self.count_sign_ins(first), (1, 1))

		settings = self.save_storefront_url("https://new.example.com")

		self.assertEqual(settings.headless_oauth_client, first)
		client = frappe.get_doc("OAuth Client", first)
		self.assertEqual(client.redirect_uris, "https://new.example.com/account/authorize")
		self.assertTrue(client.client_secret)
		self.assertNotEqual(client.client_secret, secret)
		self.assertEqual(self.count_sign_ins(first), (0, 0))

	def test_clearing_the_url_removes_the_client_and_its_sign_ins(self):
		client = self.save_storefront_url("https://keep.example.com").headless_oauth_client
		self.sign_in(client)

		settings = self.save_storefront_url(None)

		self.assertFalse(settings.headless_oauth_client)
		self.assertFalse(frappe.db.exists("OAuth Client", client))
		self.assertEqual(self.count_sign_ins(client), (0, 0))
		new_client = self.save_storefront_url("https://keep.example.com").headless_oauth_client
		self.assertNotIn(new_client, (None, client))

	def test_a_save_never_takes_over_another_client(self):
		other = frappe.get_doc(
			{
				"doctype": "OAuth Client",
				"app_name": "Warehouse App",
				"scopes": "all",
				"redirect_uris": "https://warehouse.example.com/cb",
				"default_redirect_uri": "https://warehouse.example.com/cb",
			}
		).insert(ignore_permissions=True)
		own = self.save_storefront_url("https://shop.example.com").headless_oauth_client

		for url in ("https://moved.example.com", None, "https://again.example.com"):
			with self.subTest(url=url):
				settings = frappe.get_doc("Commera Settings")
				settings.update({"headless_storefront_url": url, "headless_oauth_client": other.name})
				settings.save(ignore_permissions=True)

				self.assertNotEqual(settings.headless_oauth_client, other.name)
				other.reload()
				self.assertEqual(
					(other.app_name, other.default_redirect_uri, other.skip_authorization),
					("Warehouse App", "https://warehouse.example.com/cb", 0),
				)
		self.assertNotEqual(settings.headless_oauth_client, own)

	def test_only_the_shopper_role_may_use_the_client(self):
		client = frappe.get_doc(
			"OAuth Client", self.save_storefront_url("https://roles.example.com").headless_oauth_client
		)
		client.append("allowed_roles", {"role": "Sales User"})
		client.save(ignore_permissions=True)

		self.save_storefront_url("https://roles.example.com")

		self.assertEqual([row.role for row in client.reload().allowed_roles], ["Customer"])

	def create_shopper(self):
		return frappe.get_doc(
			{
				"doctype": "User",
				"email": f"zz-oauth-{frappe.generate_hash(length=8)}@example.com",
				"first_name": "Oauth",
				"send_welcome_email": 0,
				"roles": [{"role": "Customer"}],
			}
		).insert(ignore_permissions=True)

	def may_authorize(self, client: str, user: str) -> bool:
		with self.set_user(user):
			return OAuthWebRequestValidator().validate_client_id(client, frappe._dict())

	def test_staff_with_the_shopper_role_cannot_sign_in_to_the_storefront(self):
		client = self.save_storefront_url("https://staff.example.com").headless_oauth_client
		shopper = self.create_shopper()
		self.assertTrue(self.may_authorize(client, shopper.name))
		self.assertFalse(self.may_authorize(client, "Administrator"))
		self.sign_in(client, shopper.name)
		self.sign_in(client, self.create_shopper().name)

		shopper.add_roles("System Manager")

		self.assertFalse(self.may_authorize(client, shopper.name))
		self.assertEqual(self.count_sign_ins(client, user=shopper.name), (0, 0))
		self.assertEqual(self.count_sign_ins(client), (1, 1))

	def test_staff_can_still_use_other_clients(self):
		other = frappe.get_doc(
			{
				"doctype": "OAuth Client",
				"app_name": "Warehouse App",
				"scopes": "all",
				"redirect_uris": "https://warehouse.example.com/cb",
				"default_redirect_uri": "https://warehouse.example.com/cb",
			}
		).insert(ignore_permissions=True)
		self.save_storefront_url("https://staff.example.com")

		self.assertTrue(self.may_authorize(other.name, "Administrator"))

	def test_the_patch_ends_staff_sign_ins_and_a_client_without_a_storefront(self):
		client = self.save_storefront_url("https://patch.example.com").headless_oauth_client
		shopper = self.create_shopper().name
		self.sign_in(client)
		self.sign_in(client, shopper)

		end_old_headless_storefront_access.execute()
		self.assertEqual(self.count_sign_ins(client), (1, 1))
		self.assertEqual(self.count_sign_ins(client, user=shopper), (1, 1))

		frappe.db.set_single_value("Commera Settings", "headless_storefront_url", None)
		end_old_headless_storefront_access.execute()
		self.assertFalse(frappe.db.exists("OAuth Client", client))
		self.assertFalse(frappe.db.get_single_value("Commera Settings", "headless_oauth_client"))

	def test_a_url_that_is_not_web_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.save_storefront_url("ftp://shop.example.com")

	def test_a_shopper_signed_up_by_otp_may_use_the_client(self):
		client = frappe.get_doc(
			"OAuth Client", self.save_storefront_url("https://otp.example.com").headless_oauth_client
		)
		self.addCleanup(frappe.set_user, "Administrator")

		for purpose, create_account in (
			(SIGNUP, lambda email: sign_up(email, "Otp", "123456", "Shopper")),
			(CHECKOUT, lambda email: sign_in_at_checkout(email, "123456")),
		):
			email = f"zz-oauth-{frappe.generate_hash(length=8)}@example.com"
			frappe.cache.set_value(get_otp_key(email, purpose), "123456", expires_in_sec=60)
			with self.subTest(email), patch.object(frappe.local, "login_manager", create=True):
				create_account(email)
				frappe.set_user(email)
				self.assertTrue(client.user_has_allowed_role())
