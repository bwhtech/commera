# Copyright (c) 2025, company@bwhstudios.com and Contributors
# See license.txt

import io
import zipfile
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase
from PIL import Image, PngImagePlugin

from commera.tests.test_product_onboarding import ProductOnboardingTestCase


def make_upload(variant, colours):
	image = io.BytesIO()
	metadata = PngImagePlugin.PngInfo()
	metadata.add_text("Fixture", variant.name)
	Image.new("RGB", (1, 1)).save(image, "PNG", pnginfo=metadata)
	archive = io.BytesIO()
	with zipfile.ZipFile(archive, "w") as zip_file:
		for colour in colours:
			folder = f"{variant.item_style}/{colour}/"
			zip_file.writestr(folder, "")
			zip_file.writestr(f"{folder}{variant.name}.png", image.getvalue())
	file_doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{variant.name}.zip",
			"content": archive.getvalue(),
			"is_private": 1,
		}
	).insert()
	upload = frappe.get_doc({"doctype": "Bulk Image Upload", "folder_zip": file_doc.file_url}).insert()
	return upload, file_doc


class TestBulkImageUpload(ProductOnboardingTestCase):
	def test_each_colour_folder_lands_on_its_variant(self):
		upload, _ = make_upload(self.variant, [self.variant.attribute_value])
		upload.submit()

		self.assertEqual(len(frappe.get_doc("Style Attribute Variant", self.variant.name).images), 1)


class TestBulkImageUploadRollback(IntegrationTestCase):
	def test_a_folder_that_fails_fails_the_upload(self):
		name = f"Bulk Upload {frappe.generate_hash(length=10)}"
		item = frappe.get_doc({"doctype": "Item", "name": name, "item_code": name})
		configurator = frappe.get_doc(
			{"doctype": "Style Attribute Configurator", "name": name, "item_template": name}
		)
		item.db_insert()
		configurator.db_insert()
		variant = frappe.get_doc(
			{
				"doctype": "Style Attribute Variant",
				"configurator": name,
				"item_style": name,
				"attribute_value": "Blue",
				"display_name": "Blue",
				"images": [{"image": "/files/original.png"}],
			}
		).insert()
		upload, archive = make_upload(variant, ["Blue", "NO-SUCH-COLOUR"])
		self.addCleanup(self.delete_fixtures, upload, archive, variant, configurator, item)
		frappe.db.commit()  # nosemgrep

		files = {"attached_to_doctype": variant.doctype, "attached_to_name": variant.name}
		logs = {"import": upload.name}
		try:
			with self.assertRaisesRegex(frappe.ValidationError, "NO-SUCH-COLOUR"):
				upload.submit()
			written = frappe.get_doc("File", files)
			path = Path(written.get_full_path())
			self.assertTrue(path.is_file())
			self.assertEqual(frappe.get_doc(variant.doctype, variant.name).images[0].image, written.file_url)
			self.assertTrue(frappe.db.exists("Bulk Image Upload Log", logs))
		finally:
			frappe.db.rollback()

		self.assertEqual(upload.reload().docstatus, 0)
		self.assertEqual([row.image for row in variant.reload().images], ["/files/original.png"])
		self.assertFalse(frappe.db.exists("File", files))
		self.assertFalse(frappe.db.exists("Bulk Image Upload Log", logs))
		self.assertFalse(path.exists())

	def delete_fixtures(self, upload, archive, variant, configurator, item):
		for doc in (upload, variant, configurator, item):
			for row in doc.get_all_children():
				frappe.db.delete(row.doctype, {"name": row.name})
			frappe.db.delete(doc.doctype, {"name": doc.name})
		frappe.delete_doc(archive.doctype, archive.name)
		frappe.db.commit()  # nosemgrep
