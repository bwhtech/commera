# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Tests for api/admin/files.py: the images a merchant can reuse on a product, and reusing one.

import io
import os
from unittest import skipIf

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from PIL import Image

from commera.api.admin.catalog import add_product_images
from commera.api.admin.files import get_image_files
from commera.roles import COMMERA_ADMIN
from commera.tests.test_product_onboarding import ProductOnboardingTestCase

ON_FRAPPE_16 = frappe.__version__.startswith("16.")
NO_CHILD_TABLE_FILES = "Known gap: Frappe 16 does not attach the files of a child table to its document"


class TestImageFiles(ProductOnboardingTestCase):
	def add_file(self, label, extension="png", is_private=0):
		file_doc = frappe.new_doc("File")
		file_doc.file_name = f"{label}-{self.suffix}.{extension}"
		# Frappe gives files with the same content one URL, so every file gets its own bytes.
		file_doc.content = make_png() if extension == "png" else frappe.generate_hash(length=32)
		file_doc.is_private = is_private
		file_doc.insert()
		self.addCleanup(remove_from_disk, file_doc.get_full_path())
		return file_doc

	def get_urls(self, **params):
		return [row["file_url"] for row in get_image_files(search=self.suffix, **params)["files"]]

	def test_lists_only_public_images(self):
		image = self.add_file("shirt")
		self.add_file("price-list", extension="txt")
		self.add_file("contract", is_private=1)

		self.assertEqual(self.get_urls(), [image.file_url])

	def test_search_matches_the_file_name(self):
		self.add_file("shirt")
		mug = self.add_file("mug")

		files = get_image_files(search=f"mug-{self.suffix}")["files"]

		self.assertEqual([row["file_url"] for row in files], [mug.file_url])
		self.assertEqual(files[0]["file_name"], mug.file_name)

	def test_pages_cover_every_image_once(self):
		urls = {self.add_file(f"shirt-{index}").file_url for index in range(3)}

		first = get_image_files(search=self.suffix, page_length=2)
		second = get_image_files(search=self.suffix, start=2, page_length=2)

		self.assertTrue(first["has_more"])
		self.assertFalse(second["has_more"])
		self.assertEqual([len(first["files"]), len(second["files"])], [2, 1])
		self.assertEqual({row["file_url"] for row in first["files"] + second["files"]}, urls)

	@skipIf(ON_FRAPPE_16, NO_CHILD_TABLE_FILES)
	def test_an_image_reused_on_a_product_is_listed_once(self):
		image = self.add_file("shirt")
		image.db_set({"attached_to_doctype": "Item", "attached_to_name": self.item_template})

		add_product_images(self.variant.name, [image.file_url])

		self.assertEqual(frappe.db.count("File", {"file_url": image.file_url}), 2)
		self.assertEqual(self.get_urls(), [image.file_url])

	@skipIf(ON_FRAPPE_16, NO_CHILD_TABLE_FILES)
	def test_deleting_the_original_record_keeps_the_reused_photo(self):
		image = self.add_file("shirt")
		image.db_set({"attached_to_doctype": "Item", "attached_to_name": self.item_template})
		add_product_images(self.variant.name, [image.file_url])

		frappe.delete_doc("File", image.name)

		self.assertTrue(
			frappe.db.exists(
				"File",
				{
					"file_url": image.file_url,
					"attached_to_doctype": "Style Attribute Variant",
					"attached_to_name": self.variant.name,
				},
			)
		)

	def test_a_private_image_cannot_become_a_product_photo(self):
		private_image = self.add_file("contract", is_private=1)

		with self.assertRaises(frappe.ValidationError) as refusal:
			add_product_images(self.variant.name, [private_image.file_url])

		self.assertIn("These images are not available", str(refusal.exception))
		self.variant.reload()
		self.assertEqual(self.variant.images, [])

	def test_a_file_that_is_not_an_image_cannot_become_a_product_photo(self):
		price_list = self.add_file("price-list", extension="txt")

		with self.assertRaises(frappe.ValidationError) as refusal:
			add_product_images(self.variant.name, [price_list.file_url])

		self.assertIn("not images", str(refusal.exception))

	def test_malformed_photo_lists_are_refused_in_plain_words(self):
		for file_urls in ("[broken", [["/files/shirt.png"]], [None]):
			with self.subTest(file_urls=file_urls), self.assertRaises(frappe.ValidationError):
				add_product_images(self.variant.name, file_urls)

	def test_negative_paging_reads_the_first_page(self):
		image = self.add_file("shirt")

		self.assertEqual(self.get_urls(start=-5, page_length=-5), [image.file_url])

	def test_a_persons_photo_is_not_listed(self):
		image = self.add_file("shirt")
		avatar = self.add_file("avatar")
		# The same image also has a row with no owner record, which must not bring it back.
		frappe.copy_doc(avatar).insert()
		avatar.db_set({"attached_to_doctype": "User", "attached_to_name": "Administrator"})

		self.assertEqual(self.get_urls(), [image.file_url])

	def test_a_commera_admin_sees_images_uploaded_by_others(self):
		image = self.add_file("shirt")
		self.use_user("files-merchant@example.com", COMMERA_ADMIN)

		self.assertEqual(self.get_urls(), [image.file_url])

	def test_a_user_who_cannot_edit_products_is_refused(self):
		self.use_user("files-outsider@example.com", "Desk User")

		with self.assertRaises(frappe.PermissionError):
			get_image_files()

	def use_user(self, email, role):
		create_user(email, role)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(email)


def make_png():
	content = io.BytesIO()
	Image.frombytes("RGB", (8, 8), os.urandom(192)).save(content, format="PNG")
	return content.getvalue()


def remove_from_disk(path):
	if os.path.exists(path):
		os.remove(path)
