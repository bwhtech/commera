# Copyright (c) 2025, Frappe Technologies and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase

# Skip ERPNext's link-dependency tree (Item Group.custom_displayname is mandatory and Item pulls in full ERPNext fixtures).
IGNORE_TEST_RECORD_DEPENDENCIES = [
	"Item Group",
	"Brand",
	"Collection Product",
	"Style Attribute Configurator",
	"Item",
]

PREFIX = "Test EC"


class TestCommeraCollection(IntegrationTestCase):
	def setUp(self):
		self.tag = frappe.generate_hash(length=8)

	def make_collection(self, title, route_slug=None):
		return frappe.get_doc(
			{"doctype": "Commera Collection", "title": title, "route_slug": route_slug}
		).insert()

	def test_the_slug_is_filled_from_the_title_and_kept_through_a_rename(self):
		collection = self.make_collection(f"{PREFIX} Summer {self.tag}")
		self.assertEqual(collection.route_slug, frappe.scrub(f"{PREFIX} Summer {self.tag}"))

		collection.title = f"{PREFIX} Winter {self.tag}"
		collection.save()

		self.assertEqual(collection.route_slug, frappe.scrub(f"{PREFIX} Summer {self.tag}"))

	def test_a_typed_slug_is_scrubbed(self):
		collection = self.make_collection(f"{PREFIX} {self.tag}", route_slug=f"Typed Slug {self.tag}")

		self.assertEqual(collection.route_slug, f"typed_slug_{self.tag}")

	def test_a_taken_slug_gets_a_suffix_unless_it_was_typed(self):
		first = self.make_collection(f"{PREFIX} {self.tag}")
		second = self.make_collection(f"{PREFIX} {self.tag}")

		self.assertEqual(second.route_slug, f"{first.route_slug}_2")
		with self.assertRaises(frappe.ValidationError):
			self.make_collection(f"{PREFIX} Other {self.tag}", route_slug=first.route_slug)
