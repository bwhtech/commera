# Copyright (c) 2025, company@bwhstudios.com and contributors
# For license information, please see license.txt

import io
import zipfile

import frappe
from frappe.model.document import Document

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")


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

		with zipfile.ZipFile(file_doc.get_full_path()) as zip_file:
			for (style_name, color_name), image_files in get_images_by_folder(zip_file.namelist()).items():
				self.import_images_for_folder(
					style_name,
					color_name,
					image_files,
					zip_file,
					replace_existing=self.replace_existing,
				)

	def import_images_for_folder(
		self,
		style_name: str,
		color_name: str,
		image_files: list[str],
		zip_file: "zipfile.ZipFile",
		replace_existing: bool = False,
	):
		# No catch: a failed folder fails the submit, and the rollback deletes the saved Files.
		variant = frappe.db.get_value(
			"Style Attribute Variant", {"item_style": style_name, "attribute_value": color_name}
		)
		if not variant:
			frappe.throw(
				frappe._("Folder {0} has no matching colour {1} for product {2}.").format(
					f"{style_name}/{color_name}/", color_name, style_name
				)
			)
		variant_doc = frappe.get_doc("Style Attribute Variant", variant)
		if replace_existing:
			variant_doc.images = []
		self.import_images_in_variant(variant_doc, image_files, zip_file)
		variant_doc.save()

	def import_images_in_variant(self, variant_doc, image_files: list[str], zip_file: "zipfile.ZipFile"):
		import_count = 0
		for image_file in image_files:
			image_data = io.BytesIO(zip_file.read(image_file))
			file_doc = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": image_file.split("/")[-1],
					"attached_to_doctype": "Style Attribute Variant",
					"attached_to_name": variant_doc.name,
					"content": image_data.getvalue(),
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
