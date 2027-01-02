"""Email HTML a merchant wrote, filled with values that shoppers and other people typed."""

import re
from collections.abc import Callable

# Addresses and rich text fields hold these. A link or an image inside a value stays text.
FORMATTING_TAGS = "br|p|div|span|b|strong|i|em|u|ul|ol|li"
ESCAPED_FORMATTING = re.compile(
	rf"&lt;(?P<tag>/?(?:{FORMATTING_TAGS}))(?:\s[^<>]*?)?/?&gt;|&amp;(?P<entity>amp|lt|gt|quot|apos|nbsp|#\d+);",
	re.IGNORECASE,
)


def render_with_escaped_values(template: str, render: Callable[[str], str]) -> str:
	"""`render` the template with every value as text. The merchant's own HTML stays, and a value keeps
	its plain formatting tags without their attributes."""
	if "{{" not in template:
		return render(template)
	return ESCAPED_FORMATTING.sub(
		restore_formatting, render(f"{{% autoescape true %}}{template}{{% endautoescape %}}")
	)


def restore_formatting(match: re.Match) -> str:
	return f"<{match['tag']}>" if match["tag"] else f"&{match['entity']};"
