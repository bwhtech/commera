from unittest.mock import patch

import frappe
import requests
from frappe.core.doctype.user_permission.test_user_permission import create_user

from commera.api.admin import cloud
from commera.cloud import link, plan, signup
from commera.cloud.client import SITE_KEY_HEADER, is_linked
from commera.cloud.urls import BILLING_PATH, CONNECT_PATH, SITE_PATH, UNLINK_PATH, VERIFY_CODE_PATH
from commera.platform.roles import COMMERA_ADMIN, add_commera_roles
from commera.tests.test_cloud_link import RENAMED_SITE, SERVER_URL, SITE, CloudLinkTestCase

ACCOUNT = {
	"connect_token": "cct_secret",
	"expires_in": 900,
	"user": {
		"email": "owner@example.test",
		"full_name": "",
		"needs_profile": True,
		"terms_version": "3",
		"terms_url": f"{SERVER_URL}/terms",
		"privacy_url": f"{SERVER_URL}/privacy",
	},
	"teams": [
		{"id": "team-one", "title": "Acme", "status": "active"},
		{"id": "team-two", "title": "Banned", "status": "suspended"},
	],
}
CONNECTED = {"site": SITE, "team": "Acme", "team_status": "pending", "site_key": "cck_one.secret"}


def entitlements(push: int, whatsapp: int = 0) -> dict:
	whatsapp_limit = {"enabled": bool(whatsapp), "monthly_messages": whatsapp}
	return {
		"push": {"enabled": True, "monthly_sends": push},
		"whatsapp_shared": whatsapp_limit,
		"whatsapp_own": whatsapp_limit,
		"sms": {"enabled": False, "monthly_messages": 0},
	}


BILLING = {
	"plan": {"code": "free_self_hosted", "name": "Free", "status": "free"},
	"usage_reset_at": "2027-01-01T00:00:00Z",
	"usage": [
		{"service": "push", "enabled": True, "used": 340, "monthly_limit": 2500},
		{"service": "whatsapp_own", "enabled": False, "used": 0, "monthly_limit": 0},
		{"service": "sms", "enabled": True, "used": 0, "monthly_limit": 10},
	],
	"available_plans": [
		{"code": "free_self_hosted", "name": "Free", "entitlements": entitlements(2500)},
		{"code": "starter", "name": "Starter", "entitlements": entitlements(50000, 500)},
		{"code": "growth", "name": "Growth", "entitlements": entitlements(250000, -1)},
	],
}


def make_response(status_code: int, body) -> requests.Response:
	response = requests.Response()
	response.status_code = status_code
	response._content = frappe.as_json(body).encode()
	return response


class SignupTestCase(CloudLinkTestCase):
	"""A self-hosted site, with Commera Cloud's answers by path."""

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.cache.delete_value, signup.get_connect_token_key())
		self.answers = {
			VERIFY_CODE_PATH: (200, ACCOUNT),
			CONNECT_PATH: (200, CONNECTED),
			UNLINK_PATH: (200, {"site": SITE, "status": "unlinked"}),
			SITE_PATH: (200, {"team_status": "active"}),
			BILLING_PATH: (200, BILLING),
		}
		self.post = self.enterContext(patch("requests.post", side_effect=self.answer))
		self.get = self.enterContext(patch("requests.get", side_effect=self.answer))

	def answer(self, url, **options):
		return make_response(*self.answers[url.removeprefix(SERVER_URL)])

	def connect(self):
		signup.verify_code("challenge", "123456")
		signup.connect_site(team_title="Acme", full_name="Maya Rao", terms_version="3")


class TestSignup(SignupTestCase):
	def test_the_browser_never_gets_the_connect_token(self):
		account = signup.verify_code("challenge", " 123456 ")

		self.assertNotIn("cct_secret", frappe.as_json(account))
		self.assertEqual(self.post.call_args.kwargs["json"]["code"], "123456")

	def test_a_suspended_team_is_not_offered(self):
		self.assertEqual(
			signup.verify_code("challenge", "123456")["teams"], [{"id": "team-one", "title": "Acme"}]
		)

	def test_connect_saves_the_site_key(self):
		self.connect()

		request = self.post.call_args.kwargs
		self.assertEqual(request["headers"], {"Authorization": "Bearer cct_secret"})
		self.assertEqual((request["json"]["hostname"], request["json"]["accept_terms"]), (SITE, True))
		self.assertNotIn("team_id", request["json"])
		self.assertTrue(is_linked())

	def test_commera_cloud_reads_the_token_back_during_a_connect(self):
		read_back = []

		def answer(url, **options):
			if url.endswith(CONNECT_PATH):
				# Commera Cloud calls as a guest, in another request.
				with self.set_user("Guest"):
					read_back.append(link.verify_link(options["json"]["state"]))
				self.assertEqual(read_back[0]["verification_token"], options["json"]["verification_token"])
			return self.answer(url)

		self.post.side_effect = answer
		self.connect()

		self.assertEqual(len(read_back), 1)

	def test_an_unknown_state_gets_no_token(self):
		with self.assertRaises(frappe.DoesNotExistError):
			link.verify_link("unknown-state")

	def test_a_connect_without_a_verified_email_asks_for_a_new_code(self):
		with self.assertRaises(signup.CloudSignInError):
			signup.connect_site(team_title="Acme")
		self.post.assert_not_called()

	def test_an_expired_connect_token_asks_for_a_new_code(self):
		self.answers[CONNECT_PATH] = (401, {"code": "unauthenticated", "detail": "Expired."})
		with self.assertRaises(signup.CloudSignInError):
			self.connect()
		self.assertFalse(is_linked())

	def test_a_refusal_shows_what_to_do(self):
		self.answers[CONNECT_PATH] = (409, {"code": "pending_site_limit", "detail": "Raw detail."})
		with self.assertRaisesRegex(frappe.ValidationError, "one store until we approve it"):
			self.connect()

		self.answers[CONNECT_PATH] = (422, {"code": "verification_failed", "detail": "Port 443 is closed."})
		with self.assertRaisesRegex(
			frappe.ValidationError, f"could not open {SITE}. Check that your store is public"
		):
			self.connect()

		self.answers[CONNECT_PATH] = (422, {"code": "new_code", "detail": "Raw detail."})
		with self.assertRaisesRegex(frappe.ValidationError, "Raw detail"):
			self.connect()

	def test_only_a_wrong_code_is_refused_as_a_code(self):
		self.answers[VERIFY_CODE_PATH] = (401, {"code": "invalid_credentials"})
		with self.assertRaises(signup.CloudCodeError):
			signup.verify_code("challenge", "000000")

		self.answers[VERIFY_CODE_PATH] = (429, {"code": "rate_limited"})
		with self.assertRaises(frappe.ValidationError) as refusal:
			signup.verify_code("challenge", "000000")
		self.assertNotIsInstance(refusal.exception, signup.CloudCodeError)

	def test_a_cloud_that_is_down_is_not_a_server_error(self):
		self.post.side_effect = requests.ConnectionError("Unavailable")
		with self.assertRaisesRegex(frappe.ValidationError, "Could not reach"):
			signup.send_code("owner@example.test")

	def test_a_site_that_turned_commera_cloud_off_sends_nothing(self):
		frappe.db.set_single_value("Commera Cloud Settings", "disabled", 1)
		with self.assertRaises(frappe.ValidationError):
			signup.send_code("owner@example.test")
		self.post.assert_not_called()


class TestDisconnect(SignupTestCase):
	def test_disconnect_forgets_the_key(self):
		self.connect()
		signup.disconnect_site()

		self.assertEqual(self.post.call_args.kwargs["headers"], {SITE_KEY_HEADER: "cck_one.secret"})
		self.assertFalse(is_linked())
		self.assertIsNone(frappe.get_single("Commera Cloud Settings").site_key_value)

	def test_a_key_commera_cloud_already_dropped_is_forgotten(self):
		self.connect()
		self.answers[UNLINK_PATH] = (401, {"detail": "Invalid key."})
		signup.disconnect_site()

		self.assertFalse(is_linked())

	def test_a_failed_disconnect_keeps_the_key(self):
		self.connect()
		self.answers[UNLINK_PATH] = (500, {})
		with self.assertRaises(frappe.ValidationError):
			signup.disconnect_site()

		self.assertTrue(is_linked())

	def test_a_frappe_cloud_site_cannot_disconnect(self):
		self.connect()
		with (
			patch.dict(frappe.conf, {link.FRAPPE_CLOUD_TEAM_CONFIG_KEY: "team"}),
			self.assertRaises(frappe.ValidationError),
		):
			signup.disconnect_site()

		self.assertTrue(is_linked())


class TestPlan(SignupTestCase):
	def test_the_plan_lists_only_services_commera_shows(self):
		self.connect()
		result = plan.get_plan()

		self.assertEqual(
			(result["access"], result["name"], result["resets_on"]), ("active", "Free", "2027-01-01")
		)
		self.assertEqual(result["services"], [{"service": "push", "used": 340, "monthly_limit": 2500}])

	def test_higher_plans_come_after_the_current_one(self):
		self.connect()
		self.assertEqual([row["name"] for row in plan.get_plan()["higher_plans"]], ["Starter", "Growth"])

		current = {"code": "starter", "name": "Starter", "status": "active"}
		self.answers[BILLING_PATH] = (200, {**BILLING, "plan": current})
		self.assertEqual(
			plan.get_plan()["higher_plans"],
			[
				{
					"code": "growth",
					"name": "Growth",
					"services": [
						{"service": "push", "monthly_limit": 250000},
						{"service": "whatsapp_shared", "monthly_limit": -1},
						{"service": "whatsapp_own", "monthly_limit": -1},
					],
				}
			],
		)

	def test_a_refused_store_gets_its_reason(self):
		self.connect()
		self.answers[SITE_PATH] = (401, {"detail": "Invalid key."})
		self.assertEqual(plan.get_plan(), {"access": "refused"})

		self.answers[SITE_PATH] = (403, {"code": "team_suspended"})
		self.assertEqual(plan.get_plan(), {"access": "team_suspended"})

	def test_a_commera_cloud_without_plans_is_a_readable_error(self):
		self.connect()
		self.answers[BILLING_PATH] = (404, "404 page not found")
		with self.assertRaisesRegex(frappe.ValidationError, "Try again later"):
			plan.get_plan()


class TestCloudAdminApi(SignupTestCase):
	def test_connection_status(self):
		self.assertEqual(cloud.get_connection()["status"], "not_connected")
		self.connect()
		self.assertEqual(cloud.get_connection()["status"], "connected")

		self.site_name.return_value = RENAMED_SITE
		moved = cloud.get_connection()
		self.assertEqual((moved["status"], moved["linked_site"]), ("not_connected", SITE))

		frappe.db.set_single_value("Commera Cloud Settings", "disabled", 1)
		self.assertEqual(cloud.get_connection()["status"], "off")

	def test_a_commera_admin_reads_but_does_not_connect(self):
		add_commera_roles()
		admin = create_user("zz-cloud-admin@example.com", COMMERA_ADMIN)
		with self.set_user(admin.name):
			self.assertFalse(cloud.get_connection()["can_manage"])
			with self.assertRaises(frappe.PermissionError):
				cloud.send_code("owner@example.test")
			with self.assertRaises(frappe.PermissionError):
				cloud.disconnect_store()

	def test_other_staff_see_nothing(self):
		outsider = create_user("zz-cloud-outsider@example.com", "Purchase User")
		with self.set_user(outsider.name), self.assertRaises(frappe.PermissionError):
			cloud.get_connection()
