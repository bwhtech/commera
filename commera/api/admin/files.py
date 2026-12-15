# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import create_batch
from frappe.utils.data import cint

from commera.sdk.format import image_url
from commera.utils import IN_CLAUSE_CHUNK_SIZE

PAGE_LENGTH = 24
MAX_PAGE_LENGTH = 100
THUMBNAIL_WIDTH = 320
# File.file_type holds the extension Python guesses from the file name.
IMAGE_FILE_TYPES = ("JPG", "JPEG", "PNG", "WEBP", "GIF", "AVIF", "SVG")


@frappe.whitelist()
def get_image_files(search: str | None = None, start: int = 0, page_length: int = PAGE_LENGTH) -> dict:
	"""The public images already on the site, newest first, for a product photo to reuse."""
	frappe.has_permission("Style Attribute Variant", ptype="write", throw=True)

	filters = {"is_folder": 0, "is_private": 0, "file_type": ["in", IMAGE_FILE_TYPES]}
	if search:
		filters["file_name"] = ["like", f"%{search}%"]
	page_length = min(cint(page_length) or PAGE_LENGTH, MAX_PAGE_LENGTH)

	# Frappe adds a File row for each document that reuses an image, so rows are grouped by URL.
	rows = frappe.get_list(
		"File",
		filters=filters,
		fields=["file_url", {"MIN": "file_name", "as": "file_name"}, {"MAX": "creation", "as": "added_on"}],
		group_by="file_url",
		order_by="added_on desc, file_url asc",
		start=cint(start),
		page_length=page_length + 1,
	)
	return {
		"files": [
			{
				"file_url": row.file_url,
				"file_name": row.file_name,
				"thumbnail": image_url(row.file_url, THUMBNAIL_WIDTH),
			}
			for row in rows[:page_length]
		],
		"has_more": len(rows) > page_length,
	}


def validate_image_urls(file_urls, names_by_url: dict | None = None):
	"""Every URL must still resolve to a File, and to a public one - Style Attribute Variant.add_images only
	checks that *some* File row carries the url. Chunked: one IN (...) of every upload falls apart."""
	unique_urls = list(dict.fromkeys(file_urls))
	if not unique_urls:
		return

	files = []
	for url_chunk in create_batch(unique_urls, IN_CLAUSE_CHUNK_SIZE):
		files += frappe.get_all(
			"File", filters={"file_url": ["in", url_chunk]}, fields=["file_url", "is_private"]
		)

	names_by_url = names_by_url or {}
	existing_urls = {row.file_url for row in files}
	private_urls = {row.file_url for row in files if cint(row.is_private)}

	missing = [names_by_url.get(url, url) for url in unique_urls if url not in existing_urls]
	if missing:
		frappe.throw(
			_("These images are not on the server any more. Upload them again: {0}").format(
				", ".join(missing)
			)
		)

	private = [names_by_url.get(url, url) for url in unique_urls if url in private_urls]
	if private:
		frappe.throw(
			_("These images are private and cannot go on a storefront page: {0}").format(", ".join(private))
		)
