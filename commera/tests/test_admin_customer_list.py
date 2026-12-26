# Copyright (c) 2026, company@bwhstudios.com and Contributors

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.data import add_days, getdate

from commera.api.admin.customers import get_customer, get_customers
from commera.api.admin.orders import get_shipping_address
from commera.orders.refunds import make_refund_payment_entry
from commera.roles import COMMERA_ADMIN
from commera.tests.test_admin_customers import (
	ITEM_RATE,
	ensure_gateway,
	make_customer,
	make_item,
	make_webshop_order,
	pay_for,
)
from commera.tests.test_order_access import make_staff_user


class TestCustomerList(IntegrationTestCase):
	"""Repeat is two or more paid orders; a refunded or unpaid order does not make a repeat customer."""

	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		frappe.db.set_single_value("Commera Settings", "b2b_enabled", 0)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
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

	def test_refund_ancestor_and_gateway_payout_lookups_use_indexes(self):
		if frappe.db.db_type != "mariadb":
			self.skipTest("MariaDB query plan")
		sql = frappe.db.sql
		plan = []

		def record_plan(query, *args, **kwargs):
			if "refund_ancestor" in str(query):
				params = args[0] if args else kwargs.get("values")
				plan.extend(sql(f"EXPLAIN {query}", params, as_dict=True))
			return sql(query, *args, **kwargs)

		with patch.object(frappe.db, "sql", side_effect=record_plan):
			get_customers(search=self.prefix)
		parents = [
			row for row in plan if row.table == "refund_ancestor" and row.select_type == "RECURSIVE UNION"
		]
		self.assertTrue(parents)
		self.assertEqual({row.key for row in parents}, {"PRIMARY"})
		self.assertTrue(frappe.db.has_index("tabGateway Refund", "payment_entry_index"))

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
		self.assertEqual(self.names(sort_by="last_order", sort_order="asc")[-1], self.none)

	def test_each_row_counts_its_fully_refunded_orders(self):
		rows = {row["id"]: row for row in self.get()["customers"]}

		self.assertEqual(rows[self.refunded]["refunded_orders"], 2)
		self.assertEqual(rows[self.unpaid]["refunded_orders"], 0)
		self.assertEqual(rows[self.repeat]["refunded_orders"], 0)

	def test_batched_default_sort_metrics_match_sql_sorted_metrics(self):
		by_since = {row["id"]: row for row in self.get(sort_by="since")["customers"]}
		by_spent = {row["id"]: row for row in self.get(sort_by="spent")["customers"]}
		by_orders = {row["id"]: row for row in self.get(sort_by="orders")["customers"]}
		by_last = {row["id"]: row for row in self.get(sort_by="last_order")["customers"]}
		self.assertEqual(set(by_since), set(by_spent))
		for cid, expected in by_since.items():
			for key in ("orders", "last_order", "spent", "refunded_orders"):
				self.assertEqual(by_spent[cid][key], expected[key], f"{cid}.{key} spent sort mismatch")
				self.assertEqual(by_orders[cid][key], expected[key], f"{cid}.{key} orders sort mismatch")
				self.assertEqual(by_last[cid][key], expected[key], f"{cid}.{key} last_order sort mismatch")

	def test_orders_and_spent_filter_by_their_figures(self):
		self.assertCountEqual(self.names([["orders", ">=", 2]]), [self.repeat, self.refunded, self.unpaid])
		self.assertCountEqual(self.names([["spent", ">", 0]]), [self.once, self.repeat])
		self.assertEqual(self.names([["spent", "between", [ITEM_RATE, ITEM_RATE * 3]]]), [self.repeat])
		self.assertEqual(self.names([["orders", "=", 0]]), [self.none])
		self.assertEqual(self.names([["orders", "is", "not set"]]), [self.none])

	def test_city_filters_by_the_customer_address(self):
		hidden = self.make_address(self.once, "Pune")

		self.assertEqual(self.names([["city", "like", "%pun%"]]), [self.once])
		self.assertEqual(self.names([["city", "=", "Pune"]]), [self.once])
		self.assertCountEqual(
			self.names([["city", "is", "not set"]]), [self.none, self.repeat, self.refunded, self.unpaid]
		)

		visible = self.make_address(self.repeat, "Jaipur")
		user = make_staff_user(COMMERA_ADMIN)
		frappe.get_doc(
			{"doctype": "User Permission", "user": user, "allow": "Address", "for_value": visible.name}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)
		self.assertEqual(self.names([["city", "=", "Pune"]]), [])
		self.assertEqual(self.names([["city", "=", "Jaipur"]]), [self.repeat])
		self.assertIsNone(get_customer(self.once)["address"])
		order = frappe._dict(shipping_address_name=hidden.name, shipping_address="1 Test Road")
		self.assertIsNone(get_shipping_address(order))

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

	def make_address(self, customer, city):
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
