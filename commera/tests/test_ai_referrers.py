import frappe
from frappe.tests import UnitTestCase
from frappe.utils import add_days, today

from commera.analytics.ai_referrers import (
	AI_ASSISTANT_MEDIUM,
	AI_ASSISTANT_SOURCES,
	get_ai_assistant_sources,
	get_ai_source,
	tag_ai_visit,
)
from commera.api.admin.analytics_dashboard import get_traffic_sources
from commera.tests.test_analytics import AnalyticsCaptureTestBase

NO_UTM = {"source": None, "medium": None, "campaign": None, "term": None, "content": None}


class TestAiSource(UnitTestCase):
	def test_assistant_hosts_and_their_subdomains_are_named(self):
		for host, source in (
			("chatgpt.com", "chatgpt.com"),
			("chat.openai.com", "chatgpt.com"),
			("www.perplexity.ai", "perplexity.ai"),
			("Gemini.Google.com", "gemini.google.com"),
			("claude.ai", "claude.ai"),
		):
			with self.subTest(host=host):
				self.assertEqual(get_ai_source(host), source)

	def test_lookalike_and_unrelated_hosts_are_not(self):
		for host in ("evilchatgpt.com", "chatgpt.com.example.com", "google.com", "", None):
			with self.subTest(host=host):
				self.assertIsNone(get_ai_source(host))


class TestTagAiVisit(UnitTestCase):
	def test_an_untagged_visit_from_an_assistant_is_named_by_its_referrer(self):
		utm = tag_ai_visit(NO_UTM, "https://www.perplexity.ai/search?q=oud")
		self.assertEqual((utm["source"], utm["medium"]), ("perplexity.ai", AI_ASSISTANT_MEDIUM))

	def test_a_link_that_names_the_assistant_gets_the_medium_and_its_source_name(self):
		for source in ("chatgpt.com", "ChatGPT.com", "www.chatgpt.com", "chat.openai.com"):
			with self.subTest(source=source):
				utm = tag_ai_visit({**NO_UTM, "source": source}, "")
				self.assertEqual((utm["source"], utm["medium"]), ("chatgpt.com", AI_ASSISTANT_MEDIUM))

	def test_campaign_tags_and_other_referrers_stay_as_they_are(self):
		campaign = {**NO_UTM, "source": "newsletter", "medium": "email"}
		self.assertEqual(tag_ai_visit(campaign, "https://chatgpt.com/"), campaign)
		self.assertEqual(tag_ai_visit(NO_UTM, "https://www.google.com/"), NO_UTM)
		self.assertEqual(tag_ai_visit(NO_UTM, "not a url"), NO_UTM)

	def test_a_malformed_referrer_is_treated_as_none(self):
		for referrer in ("http://[::1", "https://[chatgpt.com]/", "https://chatgpt.com\u2100/"):
			with self.subTest(referrer=referrer):
				self.assertEqual(tag_ai_visit(NO_UTM, referrer), NO_UTM)

	def test_templates_get_a_copy_of_the_host_map(self):
		get_ai_assistant_sources()["com"] = "poisoned"
		self.assertNotIn("com", AI_ASSISTANT_SOURCES)
		self.assertIsNone(get_ai_source("example.com"))


class TestCaptureAiVisit(AnalyticsCaptureTestBase):
	def test_an_assistant_visit_shows_as_its_own_traffic_source(self):
		self.post(event="page_view", referrer="https://chatgpt.com/c/abc")
		row = self.only_captured_row(["utm_source", "utm_medium"])
		self.assertEqual((row.utm_source, row.utm_medium), ("chatgpt.com", AI_ASSISTANT_MEDIUM))
		sources = get_traffic_sources(add_days(today(), -1), today())
		self.assertIn(
			("chatgpt.com", AI_ASSISTANT_MEDIUM), {(row["source"], row["medium"]) for row in sources}
		)

	def test_a_malformed_referrer_is_still_stored(self):
		self.post(event="page_view", referrer="http://[::1")
		row = self.only_captured_row(["utm_source", "utm_medium"])
		self.assertEqual((row.utm_source, row.utm_medium), (None, None))

	def test_the_storefront_script_carries_the_assistant_hosts(self):
		html = frappe.render_template("templates/includes/analytics-events.html", {})
		self.assertIn('"perplexity.ai": "perplexity.ai"', html)
