from urllib.parse import urlsplit

from frappe.utils.data import cstr

AI_ASSISTANT_MEDIUM = "ai-assistant"

# Referrer host, or a parent domain of it, and the source name the traffic report shows.
AI_ASSISTANT_SOURCES = {
	"chatgpt.com": "chatgpt.com",
	"chat.openai.com": "chatgpt.com",
	"perplexity.ai": "perplexity.ai",
	"gemini.google.com": "gemini.google.com",
	"claude.ai": "claude.ai",
	"copilot.microsoft.com": "copilot.microsoft.com",
	"chat.deepseek.com": "deepseek.com",
	"chat.mistral.ai": "mistral.ai",
	"grok.com": "grok.com",
	"meta.ai": "meta.ai",
}


def get_ai_assistant_sources() -> dict[str, str]:
	"""The host map the storefront's analytics script tags visits with."""
	return AI_ASSISTANT_SOURCES


def get_ai_source(host: str | None) -> str | None:
	"""The assistant's source name for a host such as `www.perplexity.ai`, else None."""
	host = cstr(host).strip().lower().removeprefix("www.")
	return next(
		(
			source
			for domain, source in AI_ASSISTANT_SOURCES.items()
			if host == domain or host.endswith(f".{domain}")
		),
		None,
	)


def tag_ai_visit(utm: dict, referrer: str | None) -> dict:
	"""UTM values with an AI assistant's visit named: by its referrer when the link has no UTM tags,
	and by medium when the link names the assistant as its source only."""
	if not any(utm.values()):
		source = get_ai_source(urlsplit(cstr(referrer)).hostname)
		return {**utm, "source": source, "medium": AI_ASSISTANT_MEDIUM} if source else utm
	if not utm.get("medium") and get_ai_source(utm.get("source")):
		return {**utm, "medium": AI_ASSISTANT_MEDIUM}
	return utm
