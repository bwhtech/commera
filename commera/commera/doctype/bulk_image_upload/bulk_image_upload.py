# Copyright (c) 2025, company@bwhstudios.com and contributors
# For license information, please see license.txt

import zipfile

import frappe
from frappe.model.document import Document

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")
MAX_ZIP_ENTRIES = 2000
MAX_ENTRY_BYTES = 25 * 1024 * 1024
MAX_TOTAL_BYTES = 250 * 1024 * 1024
MAX_COMPRESSION_RATIO = 50
RATIO_CHECK_MIN_BYTES = 1024
READ_CHUNK_SIZE = 64 * 1024


class BulkImageUpload(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amended_from: DF.Link | None
		folder_zip: DF.Attach | None
		name: DF.Int | None
		replace_existing: DF.Check
	# end: auto-generated types

	def on_submit(self):
		if not self.folder_zip:
			frappe.throw(frappe._("ZIP file is required for import!"))

		if not self.folder_zip.endswith(".zip"):
			frappe.throw(frappe._("Please upload a zip file."))

		# TODO after testing
		# frappe.enqueue_doc("Bulk Image Upload", self.name, "import_images")

		self.import_images()

		# frappe.throw("Images imported successfully!")

	def import_images(self):
		# Expected zip layout: STYLE-NAME > Color > image files.
		file_doc = frappe.get_doc("File", {"file_url": self.folder_zip})

		try:
			with zipfile.ZipFile(file_doc.get_full_path()) as zip_file:
				validate_zip_archive(zip_file)
				remaining_bytes = [MAX_TOTAL_BYTES]
				for (style_name, color_name), image_files in get_images_by_folder(
					zip_file.namelist()
				).items():
					self.import_images_for_folder(
						style_name,
						color_name,
						image_files,
						zip_file,
						replace_existing=self.replace_existing,
						remaining_bytes=remaining_bytes,
					)
		except zipfile.BadZipFile:
			frappe.throw(frappe._("Invalid ZIP file."))

	def import_images_for_folder(
		self,
		style_name: str,
		color_name: str,
		image_files: list[str],
		zip_file: "zipfile.ZipFile",
		replace_existing: bool = False,
		remaining_bytes: list[int] | None = None,
	):
		# No catch: a failed folder fails the submit, and the rollback deletes the saved Files.
		variant = frappe.db.get_value(
			"Style Attribute Variant", {"item_style": style_name, "attribute_value": color_name}
		)
		if not variant:
			frappe.throw(
				frappe._("Folder {0} has no matching color {1} for product {2}.").format(
					f"{style_name}/{color_name}/", color_name, style_name
				)
			)
		variant_doc = frappe.get_doc("Style Attribute Variant", variant)
		if replace_existing:
			variant_doc.images = []
		self.import_images_in_variant(
			variant_doc,
			image_files,
			zip_file,
			remaining_bytes=remaining_bytes if remaining_bytes is not None else [MAX_TOTAL_BYTES],
		)
		variant_doc.save()

	def import_images_in_variant(
		self,
		variant_doc,
		image_files: list[str],
		zip_file: "zipfile.ZipFile",
		remaining_bytes: list[int] | None = None,
	):
		budget = remaining_bytes if remaining_bytes is not None else [MAX_TOTAL_BYTES]
		import_count = 0
		for image_file in image_files:
			content = read_bounded_entry(zip_file, image_file, budget)
			file_doc = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": image_file.split("/")[-1],
					"attached_to_doctype": "Style Attribute Variant",
					"attached_to_name": variant_doc.name,
					"content": content,
					"attached_to_field": "image",
					"is_private": 0,
				}
			)
			file_doc.save()
			variant_doc.append("images", {"image": file_doc.file_url})
			import_count += 1

		frappe.get_doc(
			{
				"doctype": "Bulk Image Upload Log",
				"import": self.name,
				"variant": variant_doc.name,
				"images_uploaded": import_count,
			}
		).insert(ignore_permissions=True)


def get_images_by_folder(paths: list[str]) -> dict[tuple[str, str], list[str]]:
	"""Image paths by (style, colour), read from each image's own path: zips made without folder entries
	work too. macOS metadata (__MACOSX/, ._*) and hidden files are skipped."""
	images = {}
	for path in sorted(paths):
		parts = path.split("/")
		if len(parts) != 3 or not all(parts) or any(part.startswith((".", "__MACOSX")) for part in parts):
			continue
		if not parts[2].lower().endswith(IMAGE_EXTENSIONS):
			continue
		images.setdefault((parts[0], parts[1]), []).append(path)
	return images


def validate_zip_archive(zip_file: zipfile.ZipFile):
	"""Reject archives whose headers exceed entry-count, size, or compression-ratio limits."""
	entries = zip_file.infolist()
	if len(entries) > MAX_ZIP_ENTRIES:
		frappe.throw(frappe._("ZIP archive exceeds the maximum of {0} entries.").format(MAX_ZIP_ENTRIES))

	total_bytes = 0
	for info in entries:
		check_entry_limits(info.filename, info.file_size, info.compress_size)
		total_bytes += info.file_size
		if total_bytes > MAX_TOTAL_BYTES:
			frappe.throw(frappe._("ZIP archive exceeds the maximum extracted size limit."))


def check_entry_limits(filename: str, uncompressed_size: int, compressed_size: int):
	if uncompressed_size > MAX_ENTRY_BYTES:
		frappe.throw(frappe._("ZIP entry {0} exceeds the maximum size limit.").format(filename))
	if uncompressed_size > 0 and compressed_size <= 0:
		frappe.throw(frappe._("ZIP entry {0} exceeds the maximum compression ratio.").format(filename))
	if (
		uncompressed_size > RATIO_CHECK_MIN_BYTES
		and uncompressed_size > compressed_size * MAX_COMPRESSION_RATIO
	):
		frappe.throw(frappe._("ZIP entry {0} exceeds the maximum compression ratio.").format(filename))


def read_bounded_entry(zip_file: zipfile.ZipFile, entry_name: str, remaining_bytes: list[int]) -> bytes:
	"""Stream a ZIP entry in chunks so headers cannot understate extracted size."""
	info = zip_file.getinfo(entry_name)
	chunks = []
	entry_read = 0
	max_for_entry = min(MAX_ENTRY_BYTES, remaining_bytes[0])
	with zip_file.open(info) as stream:
		while True:
			chunk = stream.read(min(READ_CHUNK_SIZE, max_for_entry - entry_read + 1))
			if not chunk:
				break
			entry_read += len(chunk)
			if entry_read > MAX_ENTRY_BYTES:
				frappe.throw(frappe._("ZIP entry {0} exceeds the maximum size limit.").format(entry_name))
			if entry_read > remaining_bytes[0]:
				frappe.throw(frappe._("ZIP archive exceeds the maximum extracted size limit."))
			chunks.append(chunk)

	check_entry_limits(entry_name, entry_read, info.compress_size)
	remaining_bytes[0] -= entry_read
	return b"".join(chunks)
