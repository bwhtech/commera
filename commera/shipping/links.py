# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from frappe.utils import validate_url
from frappe.utils.data import cstr


def get_web_url(url: str | None) -> str | None:
	"""The link when it is an http or https address, or a path on this site. Otherwise None."""
	url = cstr(url).strip()
	if url.startswith("/") or validate_url(url, valid_schemes=("http", "https")):
		return url
	return None
