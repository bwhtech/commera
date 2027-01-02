# Copyright (c) 2026, company@bwhstudios.com and Contributors
"""Staff limited by User Permissions list and change only the records they may open."""

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.permissions import add_permission, add_user_permission, update_permission_property
from frappe.utils.data import today

from commera.api.admin.b2b import get_quote, get_quotes
from commera.api.admin.catalog import (
	add_products_to_collection,
	get_pricing_rows,
	get_products,
	rename_collection,
)
from commera.api.admin.discounts import (
	create_codes,
	download_codes,
	get_discount,
	get_discounts,
	save_discount,
	search_targets,
)
from commera.api.admin.imports import publish_imported_products
from commera.api.admin.inventory import get_inventory, get_stock_movements, receive_stock, set_stock
from commera.api.admin.pages import get_pages
from commera.api.admin.reviews import get_reviews
from commera.commera.doctype.bulk_publish_variants.bulk_publish_variants import set_variants_published
from commera.commera.report.items_without_images_and_unpublished import items_without_images_and_unpublished
from commera.commera.report.items_without_stock import items_without_stock
from commera.commera.report.orphaned_payments import orphaned_payments
from commera.platform.roles import COMMERA_ADMIN, add_commera_roles
from commera.tests.test_admin_list_apis import AdminListTestCase
from commera.tests.test_product_onboarding import ProductOnboardingTestCase


class StaffTestCase(ProductOnboardingTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		super().setUp()
		add_commera_roles()

	def sign_in_limited_to(self, doctype: str, name: str, *roles: str):
		user = create_user(
			f"zz-limited-{frappe.generate_hash(length=8)}@example.com", *roles or [COMMERA_ADMIN]
		)
		add_user_permission(doctype, name, user.name, ignore_permissions=True)
		frappe.set_user(user.name)


class TestStaffLimitedToAnItemGroup(StaffTestCase, AdminListTestCase):
	"""Alpha is in the staff member's Item Group and Beta is not."""

	def setUp(self):
		super().setUp()
		self.search = f"Lists {self.suffix}"
		other_group = frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": f"Other Group {self.suffix}",
				"custom_displayname": f"Other Group {self.suffix}",
				"parent_item_group": "All Item Groups",
			}
		).insert()
		beta_items = [self.beta, *self.item_codes(self.beta)]
		frappe.db.set_value("Item", {"name": ["in", beta_items]}, "item_group", other_group.name)
		frappe.db.set_value(
			"Style Attribute Variant", {"item_style": self.beta}, "item_group", other_group.name
		)
		self.alpha_variant = self.get_variant(self.alpha)
		self.beta_variant = self.get_variant(self.beta)
		self.sign_in_limited_to("Item Group", self.item_group)

	def get_variant(self, item_template: str) -> str:
		return frappe.db.get_value("Style Attribute Variant", {"item_style": item_template}, "name")

	def assert_published(self, alpha: int, beta: int):
		published = [
			frappe.db.get_value("Style Attribute Variant", name, "is_published")
			for name in (self.alpha_variant, self.beta_variant)
		]
		self.assertEqual(published, [alpha, beta])

	def unpublish_both(self):
		names = [self.alpha_variant, self.beta_variant]
		frappe.db.set_value("Style Attribute Variant", {"name": ["in", names]}, "is_published", 0)

	def test_the_catalog_screens_hold_only_their_products(self):
		products = get_products(search=self.search)
		self.assertEqual([row["name"] for row in products["products"]], [self.alpha])
		self.assertEqual(products["total"], 1)

		pricing = get_pricing_rows(search=self.search)
		self.assertEqual([row["product_name"] for row in pricing["rows"]], [self.alpha])
		self.assertEqual(pricing["total"], 1)

		inventory = get_inventory(search=self.search)
		self.assertEqual({row["product_name"] for row in inventory["rows"]}, {self.alpha})
		self.assertEqual(inventory["total"], 2)

		movements = get_stock_movements(search=self.search)
		self.assertEqual({row["product_name"] for row in movements["rows"]}, {self.alpha})

		targets = search_targets("Item", search=self.search)
		self.assertEqual([row["value"] for row in targets], [self.alpha])
		groups = search_targets("Item Group", search=self.suffix)
		self.assertEqual([row["value"] for row in groups], [self.item_group])

	def test_only_their_products_go_into_a_collection(self):
		frappe.set_user("Administrator")
		role = add_role("Commera Collection", "read", "write")
		self.sign_in_limited_to("Item Group", self.item_group, COMMERA_ADMIN, role)

		self.assertEqual(add_products_to_collection([self.alpha], self.alpha_only)["updated"], [])
		with self.assertRaises(frappe.PermissionError):
			add_products_to_collection([self.beta], self.alpha_only)

	def test_naming_a_product_of_another_group_publishes_nothing(self):
		self.unpublish_both()

		with self.assertRaises(frappe.PermissionError):
			set_variants_published(1, [self.alpha_variant, self.beta_variant])
		self.assert_published(0, 0)

		self.assertEqual(set_variants_published(1, [self.alpha_variant]), {"updated_count": 1})
		self.assert_published(1, 0)

	def test_publishing_by_filter_reaches_only_their_products(self):
		self.unpublish_both()

		result = frappe.get_doc("Bulk Publish Variants").bulk_toggle_publish(
			publish=True, style_attribute_variant_list=[self.alpha_variant, self.beta_variant]
		)

		self.assertEqual(result, {"updated_count": 1, "total_matched": 1})
		self.assert_published(1, 0)

	def test_publishing_an_import_reaches_only_their_products(self):
		self.unpublish_both()

		result = publish_imported_products([self.alpha, self.beta])

		self.assertEqual(result, {"published": 1, "not_published": []})
		self.assert_published(1, 0)

	def test_the_product_reports_hold_only_their_products(self):
		self.unpublish_both()

		for report in (items_without_stock, items_without_images_and_unpublished):
			_columns, rows = report.execute()
			names = {row.name for row in rows}
			self.assertIn(self.alpha_variant, names)
			self.assertNotIn(self.beta_variant, names)

		items_without_stock.bulk_publish({})
		self.assert_published(1, 0)

	def test_stock_changes_refuse_products_of_another_group(self):
		alpha_item = self.item_codes(self.alpha)[0]
		beta_item = self.item_codes(self.beta)[0]
		beta_variant = frappe.get_doc("Style Attribute Variant", self.beta_variant, ignore_permissions=True)
		entries = frappe.db.count("Stock Entry")

		for call in (
			lambda: beta_variant.receive_stock({beta_item: 5}, {beta_item: 1}),
			lambda: receive_stock({alpha_item: 2, beta_item: 5}, {alpha_item: 1, beta_item: 1}),
			lambda: set_stock([{"item_code": beta_item, "quantity": 5, "expected_quantity": 0}]),
		):
			with self.subTest(call=call), self.assertRaises(frappe.PermissionError):
				call()

		self.assertEqual(frappe.db.count("Stock Entry"), entries)


class TestStaffLimitedToOneRecord(StaffTestCase):
	def add_quote(self, territory: str) -> str:
		quote = frappe.get_doc(
			{
				"doctype": "Quotation",
				"name": f"ZZ-ACCESS-{frappe.generate_hash(length=8)}",
				"quotation_to": "Customer",
				"customer_name": f"ZZ {self.suffix} Buyer",
				"territory": territory,
				"transaction_date": today(),
				"currency": "INR",
				"commera_is_b2b_quote": 1,
			}
		)
		quote.db_insert()
		return quote.name

	def add_territory(self, label: str) -> str:
		return (
			frappe.get_doc({"doctype": "Territory", "territory_name": f"ZZ {label} {self.suffix}"})
			.insert()
			.name
		)

	def test_the_quote_list_holds_only_the_quotes_they_can_open(self):
		territory = self.add_territory("Own")
		own, other = self.add_quote(territory), self.add_quote(self.add_territory("Other"))
		self.sign_in_limited_to("Territory", territory)

		listed = get_quotes(search=self.suffix)

		self.assertEqual([row["name"] for row in listed["quotes"]], [own])
		self.assertEqual((listed["total"], listed["tab_counts"]["requested"]), (1, 1))
		with self.assertRaises(frappe.PermissionError):
			get_quote(other)

	def test_the_review_queue_holds_only_reviews_of_their_products(self):
		other = self.make_style_attribute_variant({})
		for variant in (self.variant, other):
			frappe.get_doc(
				{
					"doctype": "Product Review",
					"name": frappe.generate_hash(length=10),
					"variant": variant.name,
					"rating": 5,
					"comment": f"Access {self.suffix}",
				}
			).db_insert()
		self.sign_in_limited_to("Style Attribute Variant", self.variant.name)

		listed = get_reviews(search=f"Access {self.suffix}")

		self.assertEqual([row["variant"] for row in listed["reviews"]], [self.variant.name])
		self.assertEqual((listed["total"], listed["tab_counts"]["unpublished"]), (1, 1))

	def test_discounts_open_only_when_permitted(self):
		own, other = (
			save_discount(
				{
					"method": "Code",
					"discount_type": "Amount Off Order",
					"value_type": "Percentage",
					"value": 10,
					"code": f"zz{self.suffix}{label}",
				}
			)["name"]
			for label in ("own", "other")
		)
		self.sign_in_limited_to("Commera Discount", own)

		listed = get_discounts(search=self.suffix)
		self.assertEqual([row["name"] for row in listed["discounts"]], [own])
		self.assertEqual((listed["total"], listed["tab_counts"]["active"]), (1, 1))
		self.assertEqual(get_discount(own)["name"], own)
		for call in (get_discount, download_codes, lambda name: create_codes(name, 1)):
			with self.assertRaises(frappe.PermissionError):
				call(other)

	def test_the_page_list_holds_only_their_pages(self):
		own, _other = (
			frappe.get_doc(
				{
					"doctype": "Shop Web Page",
					"title": f"Access {self.suffix} {label}",
					"route": f"access-{self.suffix}-{label}".lower(),
					"content": "Hello",
				}
			).insert(set_name=f"Access {self.suffix} {label}")
			for label in ("Own", "Other")
		)
		self.sign_in_limited_to("Shop Web Page", own.name)

		self.assertEqual([row["name"] for row in get_pages(search=self.suffix)["pages"]], [own.name])

	def test_a_collection_they_cannot_open_keeps_its_title(self):
		own, other = (
			frappe.get_doc(
				{"doctype": "Commera Collection", "title": f"Access {self.suffix} {label}", "enabled": 1}
			).insert()
			for label in ("Own", "Other")
		)
		role = add_role("Commera Collection", "read", "write")
		self.sign_in_limited_to("Commera Collection", own.name, role)

		rename_collection(own.name, f"Renamed {self.suffix}")
		with self.assertRaises(frappe.PermissionError):
			rename_collection(other.name, f"Taken {self.suffix}")

		self.assertEqual(frappe.db.get_value("Commera Collection", other.name, "title"), other.title)

	def test_orphaned_payments_holds_only_the_payments_of_their_company(self):
		payments = {}
		for label in ("Own", "Other"):
			company = frappe.get_doc(
				{"doctype": "Company", "name": f"ZZ {label} {self.suffix}", "company_name": label}
			)
			company.db_insert()
			payment = frappe.get_doc(
				{
					"doctype": "Payment Entry",
					"name": f"ZZ-PAY-{label}-{self.suffix}",
					"company": company.name,
					"paid_amount": 10,
					"posting_date": today(),
					"docstatus": 1,
				}
			)
			payment.db_insert()
			payments[company.name] = payment.name
		own_company, other_company = payments
		self.sign_in_limited_to("Company", own_company, "Accounts User")

		_columns, rows = orphaned_payments.execute()

		names = {row["payment_entry"] for row in rows}
		self.assertIn(payments[own_company], names)
		self.assertNotIn(payments[other_company], names)


class TestStockReceiptPermission(StaffTestCase):
	def test_staff_who_only_draft_stock_entries_book_no_stock(self):
		role = add_role("Stock Entry", "read", "write", "create")
		add_role("Style Attribute Variant", "read", role=role)
		user = create_user(f"zz-drafts-{frappe.generate_hash(length=8)}@example.com", role, "Stock User")
		user.remove_roles("Stock User")
		item_code = self.size_item_codes[0]
		entries = frappe.db.count("Stock Entry")
		frappe.set_user(user.name)

		variant = frappe.get_doc("Style Attribute Variant", self.variant.name)
		count = {"item_code": item_code, "quantity": 5, "expected_quantity": 0}
		for call in (
			lambda: variant.receive_stock({item_code: 5}, {item_code: 1}),
			lambda: receive_stock({item_code: 5}, {item_code: 1}),
			lambda: set_stock([count]),
		):
			with self.assertRaises(frappe.PermissionError):
				call()

		self.assertEqual(frappe.db.count("Stock Entry"), entries)

	def test_staff_without_variant_write_book_no_stock(self):
		role = add_role("Stock Entry", "read", "write", "create", "submit")
		add_role("Style Attribute Variant", "read", role=role)
		user = create_user(f"zz-stock-only-{frappe.generate_hash(length=8)}@example.com", role, "Stock User")
		user.remove_roles("Stock User")
		item_code = self.size_item_codes[0]
		entries = frappe.db.count("Stock Entry")
		frappe.set_user(user.name)

		variant = frappe.get_doc("Style Attribute Variant", self.variant.name)
		count = {"item_code": item_code, "quantity": 5, "expected_quantity": 0}
		for call in (
			lambda: variant.receive_stock({item_code: 5}, {item_code: 1}),
			lambda: receive_stock({item_code: 5}, {item_code: 1}),
			lambda: set_stock([count]),
		):
			with self.assertRaises(frappe.PermissionError):
				call()

		self.assertEqual(frappe.db.count("Stock Entry"), entries)


def add_role(doctype: str, *permission_types: str, role: str | None = None) -> str:
	"""A role of this test's own, with only these rights on the doctype."""
	if not role:
		role = f"ZZ Access {frappe.generate_hash(length=6)}"
		frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert()
	add_permission(doctype, role)
	for permission_type in permission_types:
		update_permission_property(doctype, role, 0, permission_type, 1, validate=False)
	return role
