# Copyright (c) 2025, company@bwhstudios.com and Contributors
# See license.txt

import io
import zipfile

import frappe
from PIL import Image

from commera.tests.test_product_onboarding import ProductOnboardingTestCase


class TestBulkImageUpload(ProductOnboardingTestCase):
	def make_upload(self, colours):
		image = io.BytesIO()
		Image.new("RGB", (1, 1)).save(image, "PNG")
		archive = io.BytesIO()
		with zipfile.ZipFile(archive, "w") as zip_file:
			for colour in colours:
				zip_file.writestr(f"{self.item_template}/{colour}/", "")
				zip_file.writestr(f"{self.item_template}/{colour}/{colour}-1.png", image.getvalue())
		file_doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"images-{self.suffix}.zip",
				"content": archive.getvalue(),
				"is_private": 1,
			}
		).insert()
		return frappe.get_doc({"doctype": "Bulk Image Upload", "folder_zip": file_doc.file_url}).insert()

	def test_each_colour_folder_lands_on_its_variant(self):
		self.make_upload([self.variant.attribute_value]).submit()

		self.assertEqual(len(frappe.get_doc("Style Attribute Variant", self.variant.name).images), 1)

	def test_a_folder_that_fails_fails_the_upload(self):
		upload = self.make_upload([self.variant.attribute_value, "NO-SUCH-COLOUR"])

		with self.assertRaisesRegex(frappe.ValidationError, "NO-SUCH-COLOUR"):
			upload.submit()
