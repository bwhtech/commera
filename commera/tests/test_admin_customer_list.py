# Copyright (c) 2026, company@bwhstudios.com and Contributors

import json

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.data import add_days, getdate

from commera.api.admin.customers import get_customer, get_customers
from commera.api.orders import make_refund_payment_entry
from commera.core import create_party
from commera.tests.test_admin_customers import (
	ITEM_RATE,
	ensure_gateway,
	make_customer,
	make_item,
	make_webshop_order,
	pay_for,
)


class TestCustomerList(IntegrationTestCase):
	"""Repeat is two or more paid orders; a refunded or unpaid order does not make a repeat customer."""

	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		ensure_gateway()
		self.prefix = f"ZZ List {frappe.generate_hash(length=6)}"
		self.item_code = make_item()
		self.none = make_customer(name=f"{self.prefix} Ada")
		self.once = make_customer(name=f"{self.prefix} Bo")
		self.repeat = make_customer(name=f"{self.prefix} Cy")
		self.refunded = make_customer(name=f"{self.prefix} Di")
		self.unpaid = make_customer(name=f"{self.prefix} Ed")
		self.pay(self.once, qty=5)
		self.pay(self.repeat)
		self.pay(self.repeat)
		for _ in range(2):
			make_refund_payment_entry(self.pay(self.refunded).name)
			make_webshop_order(self.unpaid, self.item_code, payment_mode="COD")

	def pay(self, customer, qty=1):
		return pay_for(make_webshop_order(customer, self.item_code, qty=qty, submit=True))

	def get(self, conditions=None, **kwargs):
		return get_customers(search=self.prefix, conditions=json.dumps(conditions or []), **kwargs)

	def names(self, conditions=None, **kwargs):
		return [row["id"] for row in self.get(conditions, **kwargs)["customers"]]

	def test_repeat_needs_two_paid_orders(self):
		self.assertEqual(self.names(tab="repeat"), [self.repeat])
		self.assertEqual(self.get(tab="repeat")["total"], 1)

	def test_no_orders_yet_is_counted_for_its_tab(self):
		self.assertEqual(self.names(tab="no_orders"), [self.none])
		self.assertEqual(self.get(tab="all")["tab_counts"], {"no_orders": 1})
		self.assertEqual(self.get([["orders", ">=", 1]])["tab_counts"], {"no_orders": 0})

	def test_all_lists_everyone(self):
		self.assertCountEqual(
			self.names(tab="all"), [self.none, self.once, self.repeat, self.refunded, self.unpaid]
		)

	def test_the_list_sorts_by_name_orders_and_spent(self):
		self.assertEqual(
			self.names(sort_by="name", sort_order="asc")[:3], [self.none, self.once, self.repeat]
		)
		self.assertEqual(self.names(sort_by="spent", sort_order="desc")[:2], [self.once, self.repeat])
		self.assertEqual(self.names(sort_by="orders", sort_order="asc")[:2], [self.none, self.once])

	def test_each_row_carries_its_last_order_date(self):
		rows = {row["id"]: row for row in self.get()["customers"]}

		self.assertEqual(getdate(rows[self.repeat]["last_order"]), getdate())
		self.assertIsNone(rows[self.none]["last_order"])
		self.assertEqual(self.names(sort_by="last_order", sort_order="desc")[-1], self.none)

	def test_each_row_counts_its_fully_refunded_orders(self):
		rows = {row["id"]: row for row in self.get()["customers"]}

		self.assertEqual(rows[self.refunded]["refunded_orders"], 2)
		self.assertEqual(rows[self.unpaid]["refunded_orders"], 0)
		self.assertEqual(rows[self.repeat]["refunded_orders"], 0)

	def test_orders_and_spent_filter_by_their_figures(self):
		self.assertCountEqual(self.names([["orders", ">=", 2]]), [self.repeat, self.refunded, self.unpaid])
		self.assertCountEqual(self.names([["spent", ">", 0]]), [self.once, self.repeat])
		self.assertEqual(self.names([["spent", "between", [ITEM_RATE, ITEM_RATE * 3]]]), [self.repeat])
		self.assertEqual(self.names([["orders", "=", 0]]), [self.none])
		self.assertEqual(self.names([["orders", "is", "not set"]]), [self.none])

	def test_city_filters_by_the_customer_address(self):
		make_address(self.once, "Pune")

		self.assertEqual(self.names([["city", "like", "%pun%"]]), [self.once])
		self.assertEqual(self.names([["city", "=", "Pune"]]), [self.once])
		self.assertCountEqual(
			self.names([["city", "is", "not set"]]), [self.none, self.repeat, self.refunded, self.unpaid]
		)

	def test_customer_since_filters_by_creation(self):
		tomorrow = str(add_days(getdate(), 1))

		self.assertEqual(self.names([["creation", ">", tomorrow]]), [])
		self.assertEqual(len(self.names([["creation", "<", tomorrow]])), 5)
		self.assertEqual(len(self.names([["creation", "=", str(getdate())]])), 5)
		self.assertEqual(len(self.names([["creation", "<=", str(getdate())]])), 5)
		self.assertEqual(self.names([["creation", ">", str(getdate())]]), [])

	def test_an_unknown_tab_sort_or_filter_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			get_customers(tab="vip")
		with self.assertRaises(frappe.ValidationError):
			get_customers(sort_by="email_id")
		with self.assertRaises(frappe.ValidationError):
			get_customers(conditions=json.dumps([["email_id", "=", "a@b.c"]]))


class TestCustomerListContactLine(IntegrationTestCase):
	"""Two shoppers with one name are told apart by their email, else their city."""

	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.name = f"ZZ Jo {frappe.generate_hash(length=6)}"
		self.email = f"jo-{frappe.generate_hash(length=6)}@example.com"
		self.with_email, _contact = create_party(self.email, self.name)
		self.with_city = make_customer(name=self.name)
		make_address(self.with_city, "Pune")

	def test_each_namesake_has_an_email_or_a_city(self):
		rows = {row["id"]: row for row in get_customers(search=self.name)["customers"]}

		self.assertEqual(rows[self.with_email.name]["email"], self.email)
		self.assertIsNone(rows[self.with_city]["email"])
		self.assertEqual(rows[self.with_city]["city"], "Pune")

	def test_the_profile_reads_the_contact_email_too(self):
		self.assertEqual(get_customer(self.with_email.name)["email"], self.email)

	def test_the_primary_contact_wins_over_an_older_one(self):
		make_contact(self.with_city, "older@example.com")
		make_contact(self.with_city, "primary@example.com", is_primary_contact=1)

		rows = {row["id"]: row for row in get_customers(search=self.name)["customers"]}

		self.assertEqual(rows[self.with_city]["email"], "primary@example.com")


def make_contact(customer, email, is_primary_contact=0):
	contact = frappe.get_doc(
		{
			"doctype": "Contact",
			"first_name": "ZZ Jo",
			"is_primary_contact": is_primary_contact,
			"email_ids": [{"email_id": email, "is_primary": 1}],
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	)
	contact.flags.ignore_permissions = True
	return contact.insert()


def make_address(customer, city):
	address = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": f"ZZ List {frappe.generate_hash(length=6)}",
			"address_type": "Billing",
			"address_line1": "1 Test Road",
			"city": city,
			"country": "India",
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	)
	address.flags.ignore_permissions = True
	return address.insert()
