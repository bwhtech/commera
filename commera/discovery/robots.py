"""The robots.txt that Commera writes into Website Settings, until an admin writes their own."""

import frappe
from frappe.website.utils import delete_page_cache

from commera.localization import StorefrontLanguages
from commera.localization.markets import StorefrontMarkets, get_market_rows
from commera.localization.urls import get_locale_roots

# Sentinel marking the robots.txt value as ours; absent from a non-blank value, an admin owns it.
ROBOTS_MARKER = "# managed by commera"
# Crawlers that collect text to train AI models.
AI_TRAINING_CRAWLERS = (
	"GPTBot",
	"ClaudeBot",
	"Google-Extended",
	"Applebot-Extended",
	"CCBot",
	"meta-externalagent",
	"Bytespider",
)
# Crawlers and fetchers that AI assistants use to answer a question and cite the page.
AI_SEARCH_CRAWLERS = (
	"OAI-SearchBot",
	"ChatGPT-User",
	"Claude-SearchBot",
	"Claude-User",
	"PerplexityBot",
	"Perplexity-User",
)
AI_CRAWLER_RULES = {
	"Allow all": (),
	"Block AI training": AI_TRAINING_CRAWLERS,
	"Block all AI crawlers": AI_TRAINING_CRAWLERS + AI_SEARCH_CRAWLERS,
}


def setup_robots_txt(languages=None):
	"""`languages` is a StorefrontLanguages; Commera Settings passes its own before the cache clears."""
	# Core's frappe/www/robots.py serves this value, so we only write it.
	if not is_robots_txt_managed():
		return

	site_url = frappe.utils.get_url().rstrip("/")
	robots_txt = (
		f"{ROBOTS_MARKER}\n"
		"User-agent: *\n"
		"Allow: /\n"
		"Disallow: /app\n"
		"Disallow: /api\n"
		"Disallow: /private\n"
		# Faceted/sorted/paged listings are duplicate surfaces: they burn crawl budget and dilute signals.
		"Disallow: /*?search=\n"
		"Disallow: /*?sort=\n"
		"Disallow: /*?page=\n"
		"Disallow: /*?filter=\n"
		"Disallow: /gift-cards/\n"
		"Disallow: /*/gift-cards/\n"
		f"{get_private_path_rules(languages)}\n"
		f"{get_ai_crawler_rules()}"
		f"Sitemap: {site_url}/sitemap.xml\n"
		f"# llms.txt: {site_url}/llms.txt\n"
	)
	frappe.db.set_single_value("Website Settings", "robots_txt", robots_txt)
	clear_robots_page_cache()


def is_robots_txt_managed() -> bool:
	"""Commera writes robots.txt unless an admin wrote their own in Website Settings."""
	current = frappe.db.get_single_value("Website Settings", "robots_txt") or ""
	return not current.strip() or ROBOTS_MARKER in current


def clear_robots_page_cache():
	"""Frappe keeps the rendered page for 30 minutes; a reader before the commit can store the old one."""
	delete_page_cache("robots.txt")
	frappe.db.after_commit.add(lambda: delete_page_cache("robots.txt"))


def get_private_path_rules(languages=None) -> str:
	"""Cart and account rules under every locale root that alternates() lists, the root included."""
	languages = languages or StorefrontLanguages.load()
	roots = get_locale_roots(StorefrontMarkets(languages, get_market_rows()))
	# Disallow is a prefix match: the explicit checkout line is redundant but kept deliberately.
	return "".join(
		f"Disallow: {root.prefix}/cart\nDisallow: {root.prefix}/cart/checkout\nDisallow: {root.prefix}/account\n"
		for root in roots
	)


def get_ai_crawler_rules() -> str:
	"""One group that blocks the AI crawlers the store opted out of. The rest follow the `*` group."""
	policy = frappe.db.get_single_value("Commera Settings", "ai_crawlers") or "Allow all"
	blocked = AI_CRAWLER_RULES.get(policy, ())
	if not blocked:
		return ""
	return "".join(f"User-agent: {crawler}\n" for crawler in blocked) + "Disallow: /\n\n"
