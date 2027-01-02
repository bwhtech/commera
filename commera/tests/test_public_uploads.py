# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Tests for the files staff upload for shoppers to see, sent the way the dashboard sends them.

import os
from io import BytesIO

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.handler import upload_file
from frappe.tests import IntegrationTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.api.admin.docfields import build_field
from commera.platform.roles import COMMERA_ADMIN, COMMERA_USER
from commera.tests.test_admin_files import make_png

UPLOAD_IMAGE = "commera.api.admin.files.upload_image"
UPLOAD_MEDIA = "commera.api.admin.files.upload_media"
UPLOAD_PUBLIC_FILE = "commera.api.admin.files.upload_public_file"

PLAIN_SVG = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 8 8">
<style>.a{fill:red}</style><defs><linearGradient id="g"/></defs><use xlink:href="#g"/>
<image href="data:image/png;base64,AAAA"/><a href="https://shop.example"><path class="a" d="M0 0h8v8z"/></a>
<foreignObject><div xmlns="http://www.w3.org/1999/xhtml" style="backdrop-filter:blur(4px)"></div></foreignObject>
</svg>"""

SVG_BODIES_THAT_RUN_CODE = {
	"script": "<script>alert(1)</script>",
	"event": '<g onload="alert(1)"/>',
	"link": '<a href="java&#10;script:alert(1)"><text>x</text></a>',
	"xlink": '<a xlink:href="javascript:alert(1)"/>',
	"svg data link": '<a href="data:image/svg+xml;base64,PHN2Zy8+"/>',
	"animated link": '<a><set attributeName="href" to="javascript:alert(1)"/></a>',
	"frame": '<foreignObject><iframe xmlns="http://www.w3.org/1999/xhtml" src="/app"/></foreignObject>',
	"html script": '<script xmlns="http://www.w3.org/1999/xhtml">alert(1)</script>',
}


def make_svg(body, prolog=""):
	return (
		f'{prolog}<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">{body}</svg>'
	).encode()


class TestPublicUploads(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		for key in ("request", "form_dict"):
			self.addCleanup(setattr, frappe.local, key, getattr(frappe.local, key, None))
		self.use_user("uploads-merchant@example.com", COMMERA_ADMIN)

	def use_user(self, email, *roles):
		frappe.set_user("Administrator")
		create_user(email, *roles)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(email)

	def upload(self, file_name, content, method=None, is_private=0):
		form = {"file": (BytesIO(content), file_name)}
		frappe.local.request = Request(EnvironBuilder(method="POST", data=form).get_environ())
		frappe.local.form_dict = frappe._dict(is_private=is_private)
		if method:
			frappe.local.form_dict.method = method
		uploaded = upload_file()
		file_url = uploaded["file_url"] if isinstance(uploaded, dict) else uploaded.file_url
		file = frappe.get_doc("File", {"file_url": file_url})
		self.addCleanup(lambda path: os.path.exists(path) and os.remove(path), file.get_full_path())
		return file

	def test_an_image_is_stored_as_sent_for_shoppers_to_see(self):
		for file_name, content in (
			("shirt.png", make_png()),
			("shirt.JPG", make_png()),
			("logo.svg", PLAIN_SVG),
		):
			for method in (UPLOAD_IMAGE, UPLOAD_MEDIA, UPLOAD_PUBLIC_FILE):
				with self.subTest(file_name=file_name, method=method):
					file = self.upload(file_name, content, method)
					self.assertEqual((file.is_private, file.get_content(encodings=[])), (0, content))

	def test_a_file_that_is_not_an_image_is_refused(self):
		page = b"<html><script>alert(1)</script></html>"
		for file_name in ("page.html", "page.png", "page.svg", "page.svgz", "page", "price-list.pdf"):
			for method in (UPLOAD_IMAGE, UPLOAD_MEDIA):
				with self.subTest(file_name=file_name, method=method):
					self.assertRaises(frappe.ValidationError, self.upload, file_name, page, method)
		self.assertRaises(frappe.ValidationError, self.upload, "page.html", make_png(), UPLOAD_IMAGE)

	def test_an_svg_that_runs_code_is_refused(self):
		drawings = {label: make_svg(body) for label, body in SVG_BODIES_THAT_RUN_CODE.items()}
		drawings["entity"] = make_svg(
			"<g>&x;</g>", '<!DOCTYPE svg [<!ENTITY x "<script>alert(1)</script>">]>'
		)
		drawings["stylesheet"] = make_svg("<g/>", '<?xml-stylesheet type="text/xsl" href="/files/x.xsl"?>')
		drawings["cut short"] = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script><g>'
		for label, content in drawings.items():
			for method in (UPLOAD_IMAGE, UPLOAD_MEDIA, UPLOAD_PUBLIC_FILE, None):
				with self.subTest(label, method=method):
					self.assertRaises(frappe.ValidationError, self.upload, "logo.svg", content, method)

	def test_an_article_takes_a_video(self):
		self.assertEqual(self.upload("clip.mp4", b"\0\0\0\x18ftypmp42", UPLOAD_MEDIA).is_private, 0)
		self.assertRaises(
			frappe.ValidationError, self.upload, "clip.mp4", b"\0\0\0\x18ftypmp42", UPLOAD_IMAGE
		)

	def test_a_theme_file_can_be_a_document_but_not_a_page(self):
		self.assertEqual(self.upload("sizes.csv", b"size,chest", UPLOAD_PUBLIC_FILE).is_private, 0)
		self.assertRaises(frappe.ValidationError, self.upload, "sizes.html", b"<p>", UPLOAD_PUBLIC_FILE)

	def test_store_staff_cannot_publish_a_page_through_the_plain_upload(self):
		page = b"<script>alert(1)</script>"
		svg = make_svg("<script>alert(1)</script>")
		for role in (COMMERA_ADMIN, COMMERA_USER):
			self.use_user(f"uploads-{frappe.scrub(role)}@example.com", role)
			with self.subTest(role):
				self.assertRaises(frappe.ValidationError, self.upload, "page.html", page)
				for file_name, content in (("page.html", page), ("icon.svg", svg)):
					private_file = self.upload(file_name, content, is_private=1)
					private_file.is_private = 0
					self.assertRaises(frappe.ValidationError, private_file.save)

	def test_a_refused_file_leaves_nothing_on_disk(self):
		file_name = f"page-{frappe.generate_hash(length=8)}.html"
		self.assertRaises(frappe.ValidationError, self.upload, file_name, b"<script>alert(1)</script>")
		frappe.db.rollback()
		self.assertFalse(os.path.exists(frappe.get_site_path("public", "files", file_name)))

	def test_the_plain_upload_is_unchanged_for_everyone_else(self):
		for email, roles in (
			("uploads-manager@example.com", (COMMERA_ADMIN, "System Manager")),
			("uploads-website@example.com", ("Website Manager",)),
		):
			self.use_user(email, *roles)
			with self.subTest(email):
				content = frappe.generate_hash().encode()
				self.assertEqual(self.upload("google-verification.html", content).is_private, 0)

	def test_a_user_outside_the_store_cannot_use_the_store_uploads(self):
		self.use_user("uploads-outsider@example.com", "Desk User")
		for method in (UPLOAD_IMAGE, UPLOAD_MEDIA, UPLOAD_PUBLIC_FILE):
			with self.subTest(method):
				self.assertRaises(frappe.PermissionError, self.upload, "shirt.png", make_png(), method)


class TestSettingFileVisibility(IntegrationTestCase):
	def is_public(self, **values):
		docfield = frappe.new_doc("DocField", parent="Commera Settings", fieldname="document", **values)
		return build_field(docfield, frappe._dict())["is_public_file"]

	def test_only_images_and_fields_marked_public_are_public(self):
		self.assertTrue(self.is_public(fieldtype="Attach Image"))
		self.assertTrue(self.is_public(fieldtype="Attach", make_attachment_public=1))
		self.assertFalse(self.is_public(fieldtype="Attach"))
