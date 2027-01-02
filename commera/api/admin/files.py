# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from collections.abc import Callable

import frappe
from frappe import _
from frappe.utils.data import cint

from commera.platform.roles import has_app_permission
from commera.platform.uploads import validate_image, validate_media, validate_not_a_page
from commera.sdk.format import image_url

PAGE_LENGTH = 24
MAX_PAGE_LENGTH = 100
THUMBNAIL_WIDTH = 320
# File.file_type holds the extension Python guesses from the file name.
IMAGE_FILE_TYPES = ("JPG", "JPEG", "PNG", "WEBP", "GIF", "AVIF", "SVG")
# Photos on these records show a person, so they are never offered for a product.
PERSON_DOCTYPES = ("User", "Contact", "Customer", "Employee", "Job Applicant", "Lead", "CRM Lead")


@frappe.whitelist()
@frappe.read_only()
def get_image_files(search: str | None = None, start: int = 0, page_length: int = PAGE_LENGTH) -> dict:
	"""The public images already on the site, newest first, for a product photo to reuse."""
	frappe.has_permission("Style Attribute Variant", ptype="write", throw=True)

	filters = [
		["is_folder", "=", 0],
		["is_private", "=", 0],
		["file_type", "in", IMAGE_FILE_TYPES],
		get_not_a_person_criterion(),
	]
	if search:
		filters.append(["file_name", "like", f"%{search}%"])
	page_length = min(max(cint(page_length), 0) or PAGE_LENGTH, MAX_PAGE_LENGTH)

	# Frappe adds a File row for each document that reuses an image, so rows are grouped by URL.
	rows = frappe.get_list(
		"File",
		filters=filters,
		fields=["file_url", {"MIN": "file_name", "as": "file_name"}, {"MAX": "creation", "as": "added_on"}],
		group_by="file_url",
		order_by="added_on desc, file_url asc",
		start=max(cint(start), 0),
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


def get_not_a_person_criterion():
	"""Matched by URL: one image can have several File rows, and any of them may be a person's."""
	file = frappe.qb.DocType("File")
	person_urls = (
		frappe.qb.from_(file)
		.select(file.file_url)
		.where(file.attached_to_doctype.isin(PERSON_DOCTYPES) & file.file_url.isnotnull())
	)
	return file.file_url.notin(person_urls)


@frappe.whitelist(methods=["POST"])
def upload_image() -> dict:
	"""Runs as the `method` of Frappe's upload_file, which reads the request and checks its size."""
	return save_public_upload(validate_image)


@frappe.whitelist(methods=["POST"])
def upload_media() -> dict:
	return save_public_upload(validate_media)


@frappe.whitelist(methods=["POST"])
def upload_public_file() -> dict:
	return save_public_upload(validate_not_a_page)


def save_public_upload(validate: Callable[[str, bytes], None]) -> dict:
	if not has_app_permission():
		raise frappe.PermissionError

	file_name = getattr(frappe.local, "uploaded_filename", None)
	content = getattr(frappe.local, "uploaded_file", None)
	if not file_name or not content:
		frappe.throw(_("Choose a file to upload"))
	validate(file_name, content)

	file = frappe.get_doc(doctype="File", file_name=file_name, content=content, is_private=0, folder="Home")
	file.insert()
	return {"file_name": file.file_name, "file_url": file.file_url}
