import frappe
from frappe.tests import UnitTestCase
from frappe.utils import add_days, today

from commera.analytics.ai_referrers import AI_ASSISTANT_MEDIUM, get_ai_source, tag_ai_visit
from commera.api.analytics_dashboard import get_traffic_sources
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

	def test_a_link_that_names_the_assistant_only_gets_the_medium(self):
		utm = tag_ai_visit({**NO_UTM, "source": "chatgpt.com"}, "")
		self.assertEqual((utm["source"], utm["medium"]), ("chatgpt.com", AI_ASSISTANT_MEDIUM))

	def test_campaign_tags_and_other_referrers_stay_as_they_are(self):
		campaign = {**NO_UTM, "source": "newsletter", "medium": "email"}
		self.assertEqual(tag_ai_visit(campaign, "https://chatgpt.com/"), campaign)
		self.assertEqual(tag_ai_visit(NO_UTM, "https://www.google.com/"), NO_UTM)
		self.assertEqual(tag_ai_visit(NO_UTM, "not a url"), NO_UTM)


class TestCaptureAiVisit(AnalyticsCaptureTestBase):
	def test_an_assistant_visit_shows_as_its_own_traffic_source(self):
		self.post(event="page_view", referrer="https://chatgpt.com/c/abc")
		row = self.only_captured_row(["utm_source", "utm_medium"])
		self.assertEqual((row.utm_source, row.utm_medium), ("chatgpt.com", AI_ASSISTANT_MEDIUM))
		sources = get_traffic_sources(add_days(today(), -1), today())
		self.assertIn(
			("chatgpt.com", AI_ASSISTANT_MEDIUM), {(row["source"], row["medium"]) for row in sources}
		)

	def test_the_storefront_script_carries_the_assistant_hosts(self):
		html = frappe.render_template("templates/includes/analytics-events.html", {})
		self.assertIn('"perplexity.ai": "perplexity.ai"', html)
