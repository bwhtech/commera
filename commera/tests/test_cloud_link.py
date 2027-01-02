from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import frappe
import jwt
import requests
from frappe.tests import IntegrationTestCase
from redis.exceptions import ConnectionError as RedisConnectionError
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.cloud import link
from commera.cloud.client import SITE_KEY_HEADER, call_cloud, is_linked

SERVER_URL = "https://cloud.example.test"
SITE = "shop.example.test"
RENAMED_SITE = "renamed.example.test"
LINK = {"site": SITE, "team": "Acme", "site_key": "cck_one.secret"}


def clear_attempts():
	for site in (SITE, RENAMED_SITE):
		frappe.cache.delete_value(f"{link.ATTEMPTED_CACHE_KEY}:{site}")


class CloudLinkTestCase(IntegrationTestCase):
	"""A Frappe Cloud site that tests against its own Commera Cloud, with no link yet."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(clear_attempts)
		clear_attempts()
		settings = frappe.get_single("Commera Cloud Settings")
		settings.update(
			{
				"disabled": 0,
				"server_url": None,
				"site": None,
				"team": None,
				"site_key": None,
				"linked_on": None,
				"linked_hostname": None,
				"linked_fc_team": None,
				"pending_revocation_server_url": None,
				"pending_revocation_key": None,
			}
		)
		settings.save()

		self.enterContext(
			patch.dict(
				frappe.conf,
				{
					link.CLOUD_URL_CONFIG_KEY: SERVER_URL + "/",
					"pilot_endpoint": "https://pilot.example.test",
					"pilot_auth_token": "token",
				},
			)
		)
		self.site_name = self.enterContext(patch("commera.cloud.link.get_site_name", return_value=SITE))
		self.exchange = self.enterContext(
			patch(
				"commera.cloud.link.exchange_identity_token", side_effect=lambda server_url, site: dict(LINK)
			)
		)


class TestLinkSite(CloudLinkTestCase):
	def test_a_new_site_saves_its_key(self):
		link.link_site()

		settings = frappe.get_single("Commera Cloud Settings")
		self.exchange.assert_called_once_with(SERVER_URL, SITE)
		self.assertEqual((settings.server_url, settings.site, settings.team), (SERVER_URL, SITE, "Acme"))
		self.assertEqual(settings.site_key_value, "cck_one.secret")
		self.assertTrue(is_linked())

	def test_a_linked_site_is_not_pending(self):
		self.assertTrue(link.is_link_pending())
		link.link_site()
		clear_attempts()

		self.assertFalse(link.is_link_pending())

	def test_a_site_registered_under_a_host_from_its_token_stays_linked(self):
		self.exchange.side_effect = lambda server_url, site: {**LINK, "site": "acme.frappe.cloud"}
		link.link_site()
		clear_attempts()

		self.assertEqual(frappe.get_single("Commera Cloud Settings").site, "acme.frappe.cloud")
		self.assertFalse(link.is_link_pending())

	def test_a_renamed_site_links_again_at_once(self):
		link.link_site()
		self.site_name.return_value = RENAMED_SITE

		self.assertTrue(link.is_link_pending())
		self.exchange.side_effect = lambda server_url, site: {**LINK, "site": site}
		link.link_site()

		self.exchange.assert_called_with(SERVER_URL, RENAMED_SITE)
		settings = frappe.get_single("Commera Cloud Settings")
		self.assertEqual(settings.site, RENAMED_SITE)
		self.assertEqual(settings.linked_hostname, RENAMED_SITE)
		clear_attempts()
		self.assertFalse(link.is_link_pending())

	def test_a_new_server_url_links_again(self):
		link.link_site()
		clear_attempts()

		with patch.dict(frappe.conf, {link.CLOUD_URL_CONFIG_KEY: "https://other.example.test"}):
			self.assertTrue(link.is_link_pending())

	def test_a_failed_link_is_retried_after_an_hour(self):
		self.exchange.side_effect = requests.ConnectionError("Unavailable")
		with self.assertRaises(requests.ConnectionError):
			link.link_site()

		self.assertFalse(link.is_link_pending())
		clear_attempts()
		self.assertTrue(link.is_link_pending())

	def test_a_frappe_cloud_site_links_to_commera_cloud_by_default(self):
		config = {link.CLOUD_URL_CONFIG_KEY: None, link.FRAPPE_CLOUD_TEAM_CONFIG_KEY: "TEAM-00001"}
		with patch.dict(frappe.conf, config):
			self.assertTrue(link.is_link_pending())
			link.link_site()
			clear_attempts()
			self.assertFalse(link.is_link_pending())

		self.exchange.assert_called_once_with("https://cloud.commera.app", SITE)
		self.assertEqual(frappe.get_single("Commera Cloud Settings").server_url, "https://cloud.commera.app")

	def test_a_configured_server_url_wins_over_the_default(self):
		with patch.dict(frappe.conf, {link.FRAPPE_CLOUD_TEAM_CONFIG_KEY: "TEAM-00001"}):
			self.assertEqual(link.get_server_url(), SERVER_URL)

	def test_a_site_without_a_server_url_is_left_alone(self):
		no_url = {link.CLOUD_URL_CONFIG_KEY: None}
		cases = {
			"self-hosted Pilot bench": no_url | {link.FRAPPE_CLOUD_TEAM_CONFIG_KEY: None},
			"no Pilot": no_url | {link.FRAPPE_CLOUD_TEAM_CONFIG_KEY: "TEAM-00001", "pilot_endpoint": None},
			"turned off in config": {
				link.CLOUD_URL_CONFIG_KEY: "",
				link.FRAPPE_CLOUD_TEAM_CONFIG_KEY: "TEAM-00001",
			},
		}
		for name, config in cases.items():
			with (
				self.subTest(name),
				patch.dict(frappe.conf, config),
				patch("commera.cloud.link.frappe.enqueue") as enqueue,
			):
				self.assertFalse(link.is_on_frappe_cloud())
				self.assertFalse(link.is_link_pending())
				link.queue_initial_link()
				link.queue_link_if_pending()
				link.link_site()

				enqueue.assert_not_called()
				self.exchange.assert_not_called()

	def test_a_disabled_site_clears_its_key_and_is_left_alone(self):
		link.link_site()
		self.assertTrue(is_linked())

		settings = frappe.get_single("Commera Cloud Settings")
		settings.disabled = 1
		settings.save()
		clear_attempts()

		reloaded = frappe.get_single("Commera Cloud Settings")
		self.assertIsNone(reloaded.site_key_value)
		self.assertFalse(reloaded.server_url)
		self.assertFalse(is_linked())
		self.assertFalse(link.is_on_frappe_cloud())
		self.assertFalse(link.is_link_pending())

		with patch("commera.cloud.link.frappe.enqueue") as enqueue:
			link.queue_link_if_pending()
			link.retry_after_refusal()
			link.link_site()

		enqueue.assert_not_called()
		self.assertEqual(self.exchange.call_count, 1)

	def test_disabling_revokes_the_key_at_commera_cloud(self):
		link.link_site()
		response = requests.Response()
		response.status_code = 200
		response._content = b'{"status": "unlinked"}'

		with patch("commera.cloud.link.requests.post", return_value=response) as post:
			settings = frappe.get_single("Commera Cloud Settings")
			settings.disabled = 1
			settings.save()

		post.assert_called_once_with(
			f"{SERVER_URL}/v1/site/unlink",
			headers={SITE_KEY_HEADER: "cck_one.secret"},
			timeout=link.REVOKE_TIMEOUT_SECONDS,
			allow_redirects=False,
		)
		reloaded = frappe.get_single("Commera Cloud Settings")
		self.assertIsNone(reloaded.site_key_value)
		self.assertFalse(reloaded.pending_revocation_server_url)
		self.assertIsNone(reloaded.pending_revocation_key_value)

	def test_a_failed_revocation_on_disable_is_retried_later(self):
		link.link_site()

		with (
			patch("commera.cloud.link.requests.post", side_effect=requests.ConnectionError("Unavailable")),
			patch("commera.cloud.link.frappe.enqueue") as enqueue,
		):
			settings = frappe.get_single("Commera Cloud Settings")
			settings.disabled = 1
			settings.save()

		reloaded = frappe.get_single("Commera Cloud Settings")
		self.assertIsNone(reloaded.site_key_value)
		self.assertEqual(reloaded.pending_revocation_server_url, SERVER_URL)
		self.assertEqual(reloaded.pending_revocation_key_value, "cck_one.secret")
		enqueue.assert_called_once()

		response = requests.Response()
		response.status_code = 200
		response._content = b'{"status": "unlinked"}'
		with patch("commera.cloud.link.requests.post", return_value=response) as post:
			link.retry_pending_revocation()

		post.assert_called_once_with(
			f"{SERVER_URL}/v1/site/unlink",
			headers={SITE_KEY_HEADER: "cck_one.secret"},
			timeout=link.REVOKE_TIMEOUT_SECONDS,
			allow_redirects=False,
		)
		reloaded.reload()
		self.assertFalse(reloaded.pending_revocation_server_url)
		self.assertIsNone(reloaded.pending_revocation_key_value)

	def test_uninstall_revokes_the_active_site_key(self):
		link.link_site()
		response = requests.Response()
		response.status_code = 200
		response._content = b'{"status": "unlinked"}'

		with patch("commera.cloud.link.requests.post", return_value=response) as post:
			link.revoke_on_uninstall()

		post.assert_called_once_with(
			f"{SERVER_URL}/v1/site/unlink",
			headers={SITE_KEY_HEADER: "cck_one.secret"},
			timeout=link.REVOKE_TIMEOUT_SECONDS,
			allow_redirects=False,
		)

	def test_a_team_transfer_marks_the_link_pending_and_refuses_calls(self):
		with patch.dict(frappe.conf, {link.FRAPPE_CLOUD_TEAM_CONFIG_KEY: "TEAM-00001"}):
			link.link_site()
			clear_attempts()
			self.assertTrue(is_linked())
			self.assertFalse(link.is_link_pending())

		with (
			patch.dict(frappe.conf, {link.FRAPPE_CLOUD_TEAM_CONFIG_KEY: "TEAM-00002"}),
			patch("commera.cloud.link.frappe.enqueue") as enqueue,
			patch("commera.cloud.client.requests.post") as post,
		):
			self.assertFalse(is_linked())
			self.assertTrue(link.is_link_pending())
			with self.assertRaises(frappe.ValidationError):
				call_cloud("/v1/push/send")
			post.assert_not_called()
			enqueue.assert_called_once()

			link.link_site()
			clear_attempts()
			self.assertTrue(is_linked())
			self.assertFalse(link.is_link_pending())

	def test_a_site_off_frappe_cloud_is_left_alone(self):
		with (
			patch.dict(frappe.conf, {"pilot_endpoint": None}),
			patch("commera.cloud.link.frappe.enqueue") as enqueue,
		):
			self.assertFalse(link.is_link_pending())
			link.queue_link_if_pending()
			link.link_site()

		enqueue.assert_not_called()
		self.exchange.assert_not_called()

	def test_the_hourly_check_queues_one_deduplicated_job(self):
		with patch("commera.cloud.link.frappe.enqueue") as enqueue:
			link.queue_link_if_pending()

		enqueue.assert_called_once()
		self.assertEqual(enqueue.call_args.kwargs["job_id"], "commera-cloud-link")
		self.assertTrue(enqueue.call_args.kwargs["deduplicate"])
		self.assertFalse(enqueue.call_args.kwargs["enqueue_after_commit"])

	def test_initial_link_waits_for_commit(self):
		with patch("commera.cloud.link.frappe.enqueue") as enqueue:
			link.queue_initial_link()

		enqueue.assert_called_once()
		self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])
		self.assertTrue(enqueue.call_args.kwargs["deduplicate"])

	def test_a_queue_outage_does_not_fail(self):
		with patch("commera.cloud.link.frappe.enqueue", side_effect=RedisConnectionError):
			link.queue_link()

	def test_boot_queues_link_when_pending(self):
		with patch("commera.cloud.link.frappe.enqueue") as enqueue:
			link.queue_link_on_boot()
		enqueue.assert_called_once()

		link.link_site()
		clear_attempts()
		with patch("commera.cloud.link.frappe.enqueue") as enqueue:
			link.queue_link_on_boot()
		enqueue.assert_not_called()

	def test_link_job_saves_settings_when_queued_by_a_guest(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("Guest")

		link.link_site()

		frappe.set_user("Administrator")
		self.assertEqual(frappe.get_single("Commera Cloud Settings").site_key_value, "cck_one.secret")

	def test_system_manager_can_link_now_bypassing_the_hourly_guard(self):
		self.exchange.side_effect = requests.ConnectionError("Unavailable")
		with self.assertRaises(requests.ConnectionError):
			link.link_site()
		self.assertTrue(link.has_recent_attempt())

		self.exchange.side_effect = lambda server_url, site: dict(LINK)
		result = link.link_site_now()

		self.assertEqual(result["site"], SITE)
		self.assertEqual(result["team"], "Acme")
		self.assertNotIn("site_key", result)
		self.assertEqual(self.exchange.call_count, 2)

	def test_non_system_manager_cannot_call_link_site_now(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("Guest")

		with self.assertRaises(frappe.PermissionError):
			link.link_site_now()


class TestExchangeIdentityToken(IntegrationTestCase):
	def test_get_site_name_ignores_request_host_header(self):
		previous = getattr(frappe.local, "request", None)
		frappe.local.request = Request(EnvironBuilder(headers={"Host": "forged.example.test"}).get_environ())
		try:
			with patch.dict(frappe.conf, {"host_name": None, "hostname": None}):
				self.assertEqual(link.get_site_name(), frappe.local.site)
		finally:
			frappe.local.request = previous

	def test_the_token_and_hostname_go_to_the_server_the_token_is_for(self):
		client = MagicMock()
		client.site_path.side_effect = lambda path: f"sites/test/{path}"
		token = jwt.encode(
			{"hosts": ["site-123.f.cloud", SITE]}, "unverified-test-signing-secret-32b", algorithm="HS256"
		)
		client.post.return_value = {"token": token}
		response = MagicMock()
		response.json.return_value = LINK

		with (
			patch("commera.cloud.link.PilotClient", return_value=client),
			patch("commera.cloud.link.get_sites", return_value=["site-123.example.test"]),
			patch("commera.cloud.link.requests.post", return_value=response) as post,
		):
			result = link.exchange_identity_token(SERVER_URL, "site-123.example.test")

		self.assertEqual(result, LINK)
		client.post.assert_called_once_with(
			"sites/test/central/central.api.pilot.get_team_identity_token",
			{"audience": SERVER_URL},
		)
		post.assert_called_once_with(
			f"{SERVER_URL}{link.LINK_PATH}",
			json={"token": token, "site_name": SITE},
			timeout=15,
			allow_redirects=False,
		)
		response.raise_for_status.assert_called_once()


class TestRegistrationSiteName(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.sites_path = Path(self.enterContext(TemporaryDirectory()))
		try:
			original = frappe.local.sites_path
		except AttributeError:
			self.addCleanup(lambda: delattr(frappe.local, "sites_path"))
		else:
			self.addCleanup(setattr, frappe.local, "sites_path", original)
		frappe.local.sites_path = str(self.sites_path)
		self.add_site("site-1234.example.test")

	def add_site(self, name: str):
		site = self.sites_path / name
		site.mkdir()
		(site / "site_config.json").write_text("{}")

	def token(self, hosts):
		return jwt.encode({"hosts": hosts}, "unverified-test-signing-secret-32b", algorithm="HS256")

	def test_a_placeholder_hostname_uses_a_listed_one_on_a_single_site_bench(self):
		name = link.get_registration_site_name(
			self.token(["site-1234.f.cloud", SITE, RENAMED_SITE]), "site-1234.example.test"
		)

		self.assertEqual(name, SITE)

	def test_falls_back_to_first_generated_host_when_all_hosts_are_generated(self):
		hosts = ["site-123.f.cloud", "site-456.f.cloud"]
		self.assertEqual(
			link.get_registration_site_name(self.token(hosts), "site-1234.example.test"), "site-123.f.cloud"
		)

	def test_keeps_hostname_when_token_has_no_hosts(self):
		self.assertEqual(
			link.get_registration_site_name(self.token([]), "site-1234.example.test"),
			"site-1234.example.test",
		)

	def test_a_listed_hostname_is_kept(self):
		self.assertEqual(link.get_registration_site_name(self.token([SITE, RENAMED_SITE]), SITE), SITE)

	def test_a_multi_site_bench_keeps_its_own_hostname(self):
		self.add_site(RENAMED_SITE)
		self.assertEqual(link.get_registration_site_name(self.token([RENAMED_SITE]), SITE), SITE)

	def test_ignores_symlinks_and_non_site_directories(self):
		(self.sites_path / "alias.example.test").symlink_to(self.sites_path / "site-1234.example.test")
		(self.sites_path / "assets").mkdir()
		self.assertEqual(link.get_registration_site_name(self.token([SITE]), "site-1234.example.test"), SITE)

	def test_keeps_hostname_when_bench_has_no_sites(self):
		(self.sites_path / "site-1234.example.test" / "site_config.json").unlink()
		self.assertEqual(
			link.get_registration_site_name(self.token([SITE]), "site-1234.example.test"),
			"site-1234.example.test",
		)


class TestCallCloud(CloudLinkTestCase):
	def respond(self, status_code: int, message=None):
		response = requests.Response()
		response.status_code = status_code
		response._content = frappe.as_json(message).encode()
		return patch("commera.cloud.client.requests.post", return_value=response)

	def test_a_call_sends_the_site_key(self):
		link.link_site()

		with self.respond(200, {"site": SITE}) as post:
			self.assertEqual(call_cloud("/v1/push/send"), {"site": SITE})

		self.assertEqual(post.call_args.args[0], f"{SERVER_URL}/v1/push/send")
		self.assertEqual(post.call_args.kwargs["headers"], {SITE_KEY_HEADER: "cck_one.secret"})

	def test_a_refused_key_links_again_at_most_once_an_hour(self):
		link.link_site()
		with patch("commera.cloud.link.frappe.enqueue") as enqueue, self.respond(401):
			with self.assertRaises(requests.HTTPError):
				call_cloud("/v1/push/send")
			enqueue.assert_not_called()

			clear_attempts()
			with self.assertRaises(requests.HTTPError):
				call_cloud("/v1/push/send")
			enqueue.assert_called_once()

	def test_an_unlinked_site_cannot_call(self):
		self.assertFalse(is_linked())
		with self.assertRaises(frappe.ValidationError):
			call_cloud("/v1/push/send")

	def test_a_renamed_or_cloned_site_refuses_to_send_the_old_key(self):
		link.link_site()
		self.site_name.return_value = RENAMED_SITE

		self.assertFalse(is_linked())
		with (
			patch("commera.cloud.link.frappe.enqueue") as enqueue,
			patch("commera.cloud.client.requests.post") as post,
			self.assertRaises(frappe.ValidationError),
		):
			call_cloud("/v1/push/send")

		post.assert_not_called()
		enqueue.assert_called_once()

	def test_emptying_or_changing_the_cloud_url_stops_calls_to_the_old_server(self):
		link.link_site()
		clear_attempts()

		with (
			patch.dict(frappe.conf, {link.CLOUD_URL_CONFIG_KEY: ""}),
			patch("commera.cloud.client.requests.post") as post,
		):
			self.assertFalse(is_linked())
			with self.assertRaises(frappe.ValidationError):
				call_cloud("/v1/push/send")
			post.assert_not_called()

		with (
			patch.dict(frappe.conf, {link.CLOUD_URL_CONFIG_KEY: "https://other.example.test"}),
			patch("commera.cloud.link.frappe.enqueue") as enqueue,
			patch("commera.cloud.client.requests.post") as post,
		):
			self.assertFalse(is_linked())
			with self.assertRaises(frappe.ValidationError):
				call_cloud("/v1/push/send")
			post.assert_not_called()
			enqueue.assert_called_once()

	def test_failed_cloud_calls_log_status_and_body(self):
		link.link_site()
		with (
			patch("commera.cloud.client.frappe.log_error") as log_error,
			self.respond(403, {"exc": "Commera Cloud has disabled this site."}),
			self.assertRaises(requests.HTTPError),
		):
			call_cloud("/v1/push/send")

		log_error.assert_called_once()
		self.assertEqual(log_error.call_args.kwargs["title"], "Commera Cloud API Error")
		self.assertIn("403", log_error.call_args.kwargs["message"])
		self.assertIn("disabled", log_error.call_args.kwargs["message"])
		self.assertNotIn("cck_one.secret", log_error.call_args.kwargs["message"])
