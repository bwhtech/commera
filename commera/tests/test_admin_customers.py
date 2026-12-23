# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from frappe.tests import IntegrationTestCase
from frappe.utils.data import add_days, add_months, flt, formatdate, getdate

from commera.api.admin.customer_payments import read_customer_payments
from commera.api.admin.customers import (
	CUSTOMER_ORDER_LIMIT,
	SPEND_CHART_MONTHS,
	format_address,
	get_customer,
	get_customers,
	save_customer_note,
)
from commera.api.admin.orders import get_customer_summary, get_order
from commera.orders.invoicing import create_sales_invoice
from commera.orders.refunds import get_order_payments, make_refund_payment_entry, submit_refund_payment_entry
from commera.roles import COMMERA_ADMIN
from commera.tests.test_admin_orders import (
	COMPANY,
	CURRENCY,
	ITEM_GROUP,
	ensure_fiscal_year,
)
from commera.tests.test_order_access import make_staff_user, make_website_user

ITEM_RATE = 100.0

GATEWAY = "ZZ Customer Spend Gateway"
CASH_ACCOUNT = "Cash - LSD"


def make_customer(currency=None, name=None) -> str:
	return (
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": name or f"ZZ Profile Customer {frappe.generate_hash(length=8)}",
				"customer_type": "Individual",
				"default_currency": currency,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def make_item(image=None) -> str:
	item_code = f"ZZ-PROFILE-{frappe.generate_hash(length=8)}"
	frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": item_code,
			"item_name": f"ZZ Profile Item {item_code[-4:]}",
			"item_group": ITEM_GROUP,
			"stock_uom": "Nos",
			"is_stock_item": 0,
			"image": image,
		}
	).insert(ignore_permissions=True)
	return item_code


def make_webshop_order(
	customer,
	item_code,
	qty=1,
	rate=ITEM_RATE,
	placed_on=None,
	submit=False,
	payment_mode=None,
	currency=CURRENCY,
):
	placed_on = getdate(placed_on or getdate())
	ensure_fiscal_year(placed_on)
	if payment_mode:
		ensure_payment_mode(payment_mode)
	sales_order = frappe.new_doc("Sales Order")
	sales_order.update(
		{
			"customer": customer,
			"company": COMPANY,
			"currency": currency,
			"conversion_rate": 1,
			"transaction_date": placed_on,
			"delivery_date": placed_on,
			"order_type": "Shopping Cart",
			"custom_ecommerce_payment_mode": payment_mode,
			"items": [{"item_code": item_code, "qty": qty, "rate": rate, "delivery_date": placed_on}],
		}
	)
	sales_order.flags.ignore_permissions = True
	sales_order.insert()
	if submit:
		sales_order.submit()
	return sales_order


def ensure_payment_mode(name):
	if not frappe.db.exists("Mode of Payment", name):
		frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": name, "enabled": 1}).insert(
			ignore_permissions=True
		)


class TestCustomerProfile(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		self.customer = make_customer()
		self.item_code = make_item()

	def test_lifetime_figures_are_not_capped_by_the_recent_order_list(self):
		order_count = CUSTOMER_ORDER_LIMIT + 2
		for _ in range(order_count):
			make_webshop_order(self.customer, self.item_code)

		profile = get_customer(self.customer)

		self.assertEqual(profile["orders"], order_count)
		self.assertEqual(len(profile["recent_orders"]), CUSTOMER_ORDER_LIMIT)

	def test_a_partial_return_matches_the_order_detail(self):
		from commera.tests.test_return_credit_notes import return_items, ship

		order = make_webshop_order(self.customer, self.item_code, qty=2, submit=True)
		return_items(ship(order), 1)

		[recent] = get_customer(self.customer)["recent_orders"]
		self.assertEqual(recent["item_count"], 2)
		self.assertEqual(recent["state"]["key"], "partially_returned")
		self.assertEqual(recent["state"], get_order(order.name)["state"])

	def test_days_between_orders_needs_three_orders(self):
		self.assertIsNone(get_customer(self.customer)["days_between_orders"])

		make_webshop_order(self.customer, self.item_code, placed_on=add_days(getdate(), -20))
		make_webshop_order(self.customer, self.item_code, placed_on=add_days(getdate(), -10))
		self.assertIsNone(get_customer(self.customer)["days_between_orders"])

		make_webshop_order(self.customer, self.item_code, placed_on=getdate())

		profile = get_customer(self.customer)

		self.assertEqual(profile["days_between_orders"], 10)
		self.assertEqual(profile["first_order"], add_days(getdate(), -20))
		self.assertEqual(profile["last_order"], getdate())

	def test_a_cancelled_order_is_listed_but_kept_out_of_the_figures(self):
		make_webshop_order(self.customer, self.item_code, qty=3)
		make_webshop_order(self.customer, self.item_code, qty=4, submit=True).cancel()

		profile = get_customer(self.customer)

		self.assertEqual(profile["orders"], 1)
		self.assertEqual(profile["cancelled_orders"], 1)
		self.assertEqual(len(profile["recent_orders"]), 2)
		self.assertEqual(profile["recent_orders"][0]["state"]["key"], "cancelled")
		self.assertEqual(profile["recent_orders"][0]["payment_state"]["key"], "not_charged")

	def test_a_customer_without_orders_reports_no_dates(self):
		profile = get_customer(self.customer)

		self.assertEqual(profile["orders"], 0)
		self.assertEqual(profile["spent"], 0)
		self.assertEqual(profile["paid_orders"], 0)
		self.assertIsNone(profile["first_order"])
		self.assertIsNone(profile["last_order"])
		self.assertIsNone(profile["payment_mode"])
		self.assertEqual(profile["top_products"], [])

	def test_acquisition_is_none_without_an_analytics_event(self):
		make_webshop_order(self.customer, self.item_code)

		self.assertIsNone(get_customer(self.customer)["acquisition"])

	def test_acquisition_comes_off_the_first_order(self):
		first_order = make_webshop_order(self.customer, self.item_code, placed_on=add_days(getdate(), -5))
		latest_order = make_webshop_order(self.customer, self.item_code)
		self.make_analytics_event(first_order.name, "newsletter", "spring")
		self.make_analytics_event(latest_order.name, "instagram", "summer")

		self.assertEqual(
			get_customer(self.customer)["acquisition"], {"source": "newsletter", "campaign": "spring"}
		)

	def test_an_untagged_analytics_event_is_not_an_acquisition(self):
		order = make_webshop_order(self.customer, self.item_code)
		self.make_analytics_event(order.name, None, None)

		self.assertIsNone(get_customer(self.customer)["acquisition"])

	def test_the_default_address_is_returned_as_lines(self):
		self.make_address(city="Bengaluru", is_primary_address=0, address_line1="12 Side Street")
		self.make_address(city="Mumbai", is_primary_address=1, address_line1="7 Main Street")

		profile = get_customer(self.customer)

		self.assertEqual(profile["city"], "Mumbai")
		self.assertEqual(profile["address"], "7 Main Street\nMumbai\nIndia")

	def test_city_state_and_pin_share_one_line(self):
		address = frappe._dict(
			address_line1="No. 14, 3rd Cross",
			address_line2="Near CMH Hospital",
			city="Bengaluru",
			state="Karnataka",
			pincode="560038",
			country="India",
		)
		self.assertEqual(
			format_address(address),
			"No. 14, 3rd Cross\nNear CMH Hospital\nBengaluru, Karnataka 560038\nIndia",
		)
		self.assertEqual(format_address(frappe._dict(city="Pune", pincode="411001")), "Pune 411001")
		self.assertEqual(format_address(frappe._dict(state="Goa", country="India")), "Goa\nIndia")
		self.assertIsNone(format_address(frappe._dict()))

	def test_a_customer_without_an_address_reports_none(self):
		profile = get_customer(self.customer)

		self.assertIsNone(profile["city"])
		self.assertIsNone(profile["address"])

	def make_analytics_event(self, order_id, utm_source, utm_campaign):
		return frappe.get_doc(
			{
				"doctype": "Storefront Analytics Event",
				"event": "purchase",
				"session_id": frappe.generate_hash(length=10),
				"order_id": order_id,
				"utm_source": utm_source,
				"utm_campaign": utm_campaign,
			}
		).insert(ignore_permissions=True)

	def make_address(self, city, is_primary_address, address_line1):
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": f"ZZ Profile {frappe.generate_hash(length=6)}",
				"address_type": "Billing",
				"address_line1": address_line1,
				"city": city,
				"country": "India",
				"is_primary_address": is_primary_address,
				"links": [{"link_doctype": "Customer", "link_name": self.customer}],
			}
		)
		address.flags.ignore_permissions = True
		return address.insert()


class TestCustomerNote(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		self.customer = make_customer()

	def test_a_note_round_trips_through_the_profile(self):
		saved = save_customer_note(self.customer, "Prefers a call before delivery.")

		self.assertEqual(saved, "Prefers a call before delivery.")
		self.assertEqual(get_customer(self.customer)["note"], "Prefers a call before delivery.")

	def test_tags_come_back_as_a_list(self):
		frappe.db.set_value("Customer", self.customer, "_user_tags", ",VIP,Wholesale")

		self.assertEqual(get_customer(self.customer)["tags"], ["VIP", "Wholesale"])

	def test_an_unwritten_note_reads_as_an_empty_string(self):
		self.assertEqual(get_customer(self.customer)["note"], "")

	def test_a_website_user_cannot_write_a_note(self):
		frappe.set_user(make_website_user())

		with self.assertRaises(frappe.PermissionError):
			save_customer_note(self.customer, "tampered")


class TestCustomerAccess(IntegrationTestCase):
	"""The profile and list only expose sections the customer reader can access."""

	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		self.customer = make_customer()

	def test_a_sales_user_reads_customer_data_without_payment_or_discount_uses(self):
		order = make_webshop_order(self.customer, make_item())
		self.make_discount_use(order)
		frappe.set_user(make_staff_user("Sales User"))
		self.assertFalse(frappe.has_permission("Payment Entry", ptype="read"))

		profile = get_customer(self.customer)
		self.assertEqual(profile["id"], self.customer)
		self.assertEqual([row["name"] for row in profile["recent_orders"]], [order.name])
		self.assertNotIn("spent", profile)
		self.assertNotIn("discount_uses", profile)

		page = get_customers(
			search=self.customer, tab="repeat", sort_by="spent", conditions=[["spent", ">", 1]]
		)
		self.assertEqual([row["id"] for row in page["customers"]], [self.customer])
		self.assertNotIn("spent", page["customers"][0])
		self.assertNotIn("spent", page["sort_fields"])
		self.assertNotIn("spent", page["filter_fields"])
		self.assertNotIn("repeat", page["tabs"])

		frappe.set_user("Administrator")
		frappe.set_user(make_staff_user(COMMERA_ADMIN))
		self.assertTrue(frappe.has_permission("Commera Discount", ptype="read"))
		self.assertNotIn("discount_uses", get_customer(self.customer))

	def test_permitted_order_scope_applies_to_history_and_customer_totals(self):
		order = make_webshop_order(self.customer, make_item())
		self.make_discount_use(order)
		other_customer = make_customer()
		visible = make_webshop_order(other_customer, make_item())
		self.make_discount_use(visible)
		user = make_staff_user("System Manager")
		frappe.get_doc("User", user).add_roles(COMMERA_ADMIN)
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "Customer",
				"for_value": other_customer,
				"applicable_for": "Sales Order",
			}
		).insert(ignore_permissions=True)
		frappe.set_user(user)

		profile = get_customer(self.customer)
		self.assertEqual(profile["recent_orders"], [])
		self.assertEqual(profile["discount_uses"], [])
		self.assertEqual(get_customer_summary(self.customer)["orders"], 0)

		page = get_customers(search=self.customer, tab="no_orders")
		self.assertEqual([row["orders"] for row in page["customers"]], [0])
		uses = get_customer(other_customer)["discount_uses"]
		self.assertEqual([row["sales_order"] for row in uses], [visible.name])

	def make_discount_use(self, order):
		frappe.get_doc(
			{
				"doctype": "Commera Discount Use",
				"discount": "ZZ Discount",
				"customer": order.customer,
				"sales_order": order.name,
				"base_amount": 10,
			}
		).db_insert()


def ensure_gateway():
	"""create_payment_entry needs a mode of payment with a default account for the company."""
	if not frappe.db.exists("Mode of Payment", GATEWAY):
		frappe.get_doc(
			{"doctype": "Mode of Payment", "mode_of_payment": GATEWAY, "enabled": 1, "type": "Bank"}
		).insert(ignore_permissions=True)
	mode_of_payment = frappe.get_doc("Mode of Payment", GATEWAY)
	if not any(row.company == COMPANY for row in mode_of_payment.accounts):
		mode_of_payment.append("accounts", {"company": COMPANY, "default_account": CASH_ACCOUNT})
		mode_of_payment.save(ignore_permissions=True)


def pay_for(sales_order):
	"""Bill and capture an order the way checkout does."""
	sales_order.db_set("custom_ecommerce_payment_mode", GATEWAY, update_modified=False)
	reference = f"zz_spend_{frappe.generate_hash(length=10)}"
	create_sales_invoice(sales_order, GATEWAY, flt(sales_order.grand_total), reference)
	return sales_order


class TestCustomerSpent(IntegrationTestCase):
	"""Spent is money received for the customer's orders less refunds, never placed order value."""

	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		ensure_gateway()
		self.customer = make_customer()
		self.item_code = make_item()

	def test_an_unpaid_order_does_not_count_as_spent(self):
		make_webshop_order(self.customer, self.item_code, submit=True, payment_mode=GATEWAY)
		make_webshop_order(self.customer, self.item_code, payment_mode="COD")

		profile = get_customer(self.customer)

		self.assertEqual(profile["orders"], 2)
		self.assertEqual(profile["spent"], 0)
		self.assertEqual(profile["paid_orders"], 0)
		self.assertEqual(profile["payment_pending_orders"], 1)
		self.assertEqual(profile["cash_on_delivery_orders"], 1)
		self.assertIsNone(profile["average_order"])

	def test_a_fully_refunded_order_is_not_a_paid_order(self):
		for _ in range(2):
			make_refund_payment_entry(
				pay_for(make_webshop_order(self.customer, self.item_code, submit=True)).name
			)

		profile = get_customer(self.customer)

		self.assertEqual(profile["orders"], 2)
		self.assertEqual(profile["spent"], 0)
		self.assertEqual(profile["paid_orders"], 0)
		self.assertEqual(profile["refunded_orders"], 2)
		self.assertIsNone(profile["average_order"])
		self.assertEqual(get_customer_summary(self.customer)["refunded_orders"], 2)

	def test_refund_counts_use_invoice_currency_conversion(self):
		order = make_webshop_order(self.customer, self.item_code, submit=True)
		invoice = create_sales_invoice(order, GATEWAY, 0, None)
		receipt = get_payment_entry("Sales Invoice", invoice.name, bank_account=CASH_ACCOUNT)
		receipt.reference_no = f"zz_fx_{frappe.generate_hash(length=10)}"
		receipt.reference_date = getdate()
		receipt.insert().submit()
		refund = submit_refund_payment_entry(order.name, receipt, ITEM_RATE)

		# Model a foreign invoice and a receipt booked at a later exchange rate.
		invoice.db_set({"currency": "USD", "party_account_currency": "USD", "conversion_rate": 2})
		receipt.db_set(
			{
				"paid_from_account_currency": "USD",
				"source_exchange_rate": 3,
				"base_paid_amount": ITEM_RATE * 3,
			}
		)
		frappe.db.set_value("Payment Entry", refund, "base_paid_amount", ITEM_RATE * 2)

		self.assertEqual(get_customer_summary(self.customer)["refunded_orders"], 1)
		self.assertEqual(get_customer(self.customer)["spent"], 0)

		frappe.db.set_value("Payment Entry", refund, "remarks", "Legacy refund")
		self.assertAlmostEqual(get_customer(self.customer)["spent"], ITEM_RATE * 2 / 3, places=2)

	def test_a_part_refunded_order_is_still_a_paid_order(self):
		order = pay_for(make_webshop_order(self.customer, self.item_code, qty=2, submit=True))
		make_refund_payment_entry(order.name, amount=ITEM_RATE)

		profile = get_customer(self.customer)

		self.assertEqual(profile["paid_orders"], 1)
		self.assertAlmostEqual(profile["average_order"], ITEM_RATE)

	def test_a_paid_order_counts_its_payment(self):
		pay_for(make_webshop_order(self.customer, self.item_code, qty=2, submit=True))
		make_webshop_order(self.customer, self.item_code, submit=True)

		profile = get_customer(self.customer)

		self.assertAlmostEqual(profile["spent"], ITEM_RATE * 2)
		self.assertEqual(profile["paid_orders"], 1)
		self.assertAlmostEqual(profile["average_order"], ITEM_RATE * 2)
		self.assertAlmostEqual(profile["spent_by_month"][-1]["spent"], ITEM_RATE * 2)

	def test_a_refund_made_in_the_gateway_dashboard_comes_off_spent(self):
		self.settle_gateway_refund(pay_for(make_webshop_order(self.customer, self.item_code, submit=True)))
		self.assertEqual(self.read_refund_figures(), [0, 1] * 3)

		# A payout with both a Payment Entry and a gateway row comes off once.
		order = pay_for(make_webshop_order(self.customer, self.item_code, submit=True))
		request = self.settle_gateway_refund(order, refunded=0)
		self.settle_gateway_refund(
			order, payment_entry=make_refund_payment_entry(order.name), request=request
		)
		self.assertEqual(self.read_refund_figures(), [0, 2] * 3)

	def test_gateway_refund_matches_only_receipts_allocated_to_its_order(self):
		order, sibling = [
			pay_for(make_webshop_order(self.customer, self.item_code, submit=True)) for _ in range(2)
		]
		receipt, other_receipt = [get_order_payments(row.name)[0] for row in (order, sibling)]
		frappe.db.set_value("Payment Entry", other_receipt.name, "reference_no", receipt.reference_no)
		self.settle_gateway_refund(order)

		self.assertEqual(self.read_refund_figures(), [100, 1] * 3)

	def test_twice_amended_gateway_payout_uses_its_original_link(self):
		order = pay_for(make_webshop_order(self.customer, self.item_code, submit=True))
		original = make_refund_payment_entry(order.name, amount=40)
		request = self.settle_gateway_refund(order, refunded=40, payment_entry=original)
		payout = frappe.get_doc("Payment Entry", original)
		for _ in range(2):
			payout.db_set("docstatus", 2)
			amendment = frappe.copy_doc(payout)
			amendment.update(
				{"name": frappe.generate_hash(length=12), "docstatus": 1, "amended_from": payout.name}
			)
			amendment.db_insert()
			payout = amendment

		self.assertEqual(self.read_refund_figures(), [60, 0] * 3)
		frappe.db.delete("Gateway Refund", {"payment_request": request.name})
		request.db_set("refund_payment_entries", f"other,{original},another")
		self.assertEqual(self.read_refund_figures(), [60, 0] * 3)

	def test_legacy_gateway_link_matches_a_complete_literal_payout_name(self):
		order = pay_for(make_webshop_order(self.customer, self.item_code, submit=True))
		payout = frappe.get_doc("Payment Entry", make_refund_payment_entry(order.name, amount=20))
		payout.db_set("docstatus", 2)
		copy = frappe.copy_doc(payout)
		copy.update({"name": f"{payout.name}_copy", "docstatus": 1})
		copy.db_insert()
		request = self.settle_gateway_refund(order, refunded=30)
		request.db_set("refund_payment_entries", f"{payout.name}-copy")

		self.assertEqual(self.read_refund_figures(), [50, 0] * 3)

	def test_mpesa_uses_the_larger_of_request_total_and_linked_plus_unlinked_payouts(self):
		order = pay_for(make_webshop_order(self.customer, self.item_code, submit=True))
		linked = make_refund_payment_entry(order.name, amount=30)
		make_refund_payment_entry(order.name, amount=20)
		failed = make_refund_payment_entry(order.name, amount=10)
		frappe.db.set_value("Payment Entry", failed, "mode_of_payment", "Cash")
		frappe.get_doc(
			{
				"doctype": "Payment Gateway Profile",
				"name": GATEWAY,
				"gateway_settings": "Mpesa Gateway Settings",
			}
		).db_insert()
		request = self.settle_gateway_refund(order, refunded=30, payment_entry=linked)
		request.db_set("refund_amount", 70)
		frappe.get_doc(
			{
				"doctype": "Gateway Refund",
				"name": frappe.generate_hash(length=12),
				"payment_request": request.name,
				"payment_entry": failed,
				"status": "Failed",
				"amount": 10,
			}
		).db_insert()

		self.assertEqual(self.read_refund_figures(), [30, 0] * 3)
		request.db_set("refund_amount", 40)
		self.assertEqual(self.read_refund_figures(), [50, 0] * 3)

	def test_gateway_refunds_keep_their_event_dates_when_the_request_is_edited(self):
		order = pay_for(make_webshop_order(self.customer, self.item_code, submit=True))
		request = self.settle_gateway_refund(order, refunded=0)
		dates = [getdate(add_months(getdate(), offset)) for offset in (-3, -2, -1)]
		request.db_set("creation", dates[0])
		for date, amount in zip(dates[1:], (20, 30), strict=True):
			frappe.get_doc(
				{
					"doctype": "Gateway Refund",
					"name": frappe.generate_hash(length=12),
					"payment_request": request.name,
					"status": "Processed",
					"creation": date,
					"amount": amount,
				}
			).db_insert()
		request.db_set("refund_amount", 60)
		request.db_set("modified", getdate())

		refunds = [row for row in read_customer_payments(self.customer) if row.amount < 0]
		self.assertCountEqual(
			[(getdate(row.posting_date), row.amount) for row in refunds],
			list(zip(dates, (-10, -20, -30), strict=True)),
		)

	def settle_gateway_refund(self, order, refunded=ITEM_RATE, payment_entry=None, request=None):
		"""What the gateway webhook writes for a refund: the request's refund amount and a Processed row."""
		if not request:
			request = frappe.get_doc(
				{
					"doctype": "Gateway Payment Request",
					"name": frappe.generate_hash(length=12),
					"ref_doctype": "Sales Order",
					"ref_docname": order.name,
					"order_ref": get_order_payments(order.name)[0].reference_no,
					"gateway": GATEWAY,
					"amount": ITEM_RATE,
				}
			)
			request.db_insert()
		request.db_set("refund_amount", refunded)
		if refunded:
			row = {"payment_request": request.name, "payment_entry": payment_entry, "amount": refunded}
			frappe.get_doc(
				{"doctype": "Gateway Refund", "name": frappe.generate_hash(length=12), "status": "Processed"}
			).update(row).db_insert()
		return request

	def read_refund_figures(self):
		profile = get_customer(self.customer)
		summary = get_customer_summary(self.customer)
		row = get_customers(search=self.customer)["customers"][0]
		figures = [profile["spent"], profile["refunded_orders"], summary["spent"], summary["refunded_orders"]]
		return [round(flt(figure), 2) for figure in [*figures, row["spent"], row["refunded_orders"]]]

	def test_a_refund_comes_off_spent(self):
		refunded = pay_for(make_webshop_order(self.customer, self.item_code, submit=True))
		pay_for(make_webshop_order(self.customer, self.item_code, qty=3, submit=True))
		make_refund_payment_entry(refunded.name)

		self.assertAlmostEqual(get_customer(self.customer)["spent"], ITEM_RATE * 3)

	def test_the_list_and_the_profile_agree(self):
		refunded = pay_for(make_webshop_order(self.customer, self.item_code, submit=True))
		pay_for(make_webshop_order(self.customer, self.item_code, qty=2, submit=True))
		make_refund_payment_entry(refunded.name, amount=ITEM_RATE / 2)
		name = frappe.db.get_value("Customer", self.customer, "customer_name")

		row = get_customers(search=name)["customers"][0]

		self.assertAlmostEqual(row["spent"], get_customer(self.customer)["spent"])
		self.assertAlmostEqual(row["spent"], ITEM_RATE * 2.5)
		self.assertEqual(row["orders"], 2)

		user = make_staff_user(COMMERA_ADMIN)
		visible_payment = frappe.db.get_value(
			"Payment Entry",
			{"party": self.customer, "payment_type": "Receive", "base_paid_amount": ITEM_RATE * 2},
		)
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "Payment Entry",
				"for_value": visible_payment,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)
		profile = get_customer(self.customer)
		self.assertEqual(profile["orders"], 2)
		self.assertEqual(profile["paid_orders"], 1)
		self.assertEqual(profile["spent"], ITEM_RATE * 2)
		self.assertEqual(get_order(refunded.name)["customer_summary"]["spent"], ITEM_RATE * 2)
		self.assertEqual(get_customers(search=name, tab="repeat")["total"], 0)
		self.assertEqual(get_customers(search=name, conditions=[["spent", ">", ITEM_RATE * 2]])["total"], 0)

	def test_shared_receipt_attributes_refunds_to_their_orders(self):
		visible = make_webshop_order(self.customer, self.item_code, submit=True, payment_mode=GATEWAY)
		restricted = make_webshop_order(self.customer, self.item_code, qty=9, submit=True)
		visible_invoice = create_sales_invoice(visible, GATEWAY, 0, None)
		restricted_invoice = create_sales_invoice(restricted, GATEWAY, 0, None)
		receipt = get_payment_entry("Sales Invoice", visible_invoice.name, bank_account=CASH_ACCOUNT)
		receipt.append(
			"references",
			{
				"reference_doctype": "Sales Invoice",
				"reference_name": restricted_invoice.name,
				"allocated_amount": restricted_invoice.outstanding_amount,
			},
		)
		receipt.paid_amount += restricted_invoice.outstanding_amount
		receipt.received_amount = receipt.paid_amount
		receipt.reference_no = f"zz_shared_{frappe.generate_hash(length=10)}"
		receipt.reference_date = getdate()
		receipt.insert().submit()
		submit_refund_payment_entry(restricted.name, receipt, receipt.paid_amount)

		user = make_staff_user(COMMERA_ADMIN)
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "Sales Order",
				"for_value": visible.name,
				"applicable_for": "Sales Order",
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)

		profile = get_customer(self.customer)
		self.assertEqual(profile["orders"], 1)
		self.assertEqual(profile["recent_orders"][0]["payment_state"]["key"], "paid")
		self.assertEqual(get_customers(search=self.customer)["customers"][0]["refunded_orders"], 0)

		submit_refund_payment_entry(visible.name, receipt, ITEM_RATE / 2)
		profile = get_customer(self.customer)
		self.assertAlmostEqual(profile["spent"], ITEM_RATE / 2)
		self.assertAlmostEqual(profile["spent_by_month"][-1]["spent"], ITEM_RATE / 2)
		self.assertAlmostEqual(get_customer_summary(self.customer)["spent"], ITEM_RATE / 2)
		self.assertAlmostEqual(get_customers(search=self.customer)["customers"][0]["spent"], ITEM_RATE / 2)

	def test_a_refund_of_a_split_payment_comes_off_spent_once(self):
		order = make_webshop_order(self.customer, self.item_code, qty=2, submit=True)
		invoice = create_sales_invoice(order, GATEWAY, 0, None)
		receipts = []
		for _ in range(2):
			receipt = get_payment_entry(
				"Sales Invoice", invoice.name, party_amount=ITEM_RATE, bank_account=CASH_ACCOUNT
			)
			receipt.reference_no = order.name
			receipt.reference_date = getdate()
			receipts.append(receipt.insert().submit())
		refund = submit_refund_payment_entry(order.name, receipts[0], ITEM_RATE / 2)
		name = frappe.db.get_value("Customer", self.customer, "customer_name")

		self.assertAlmostEqual(get_customer(self.customer)["spent"], ITEM_RATE * 1.5)
		self.assertAlmostEqual(get_customers(search=name)["customers"][0]["spent"], ITEM_RATE * 1.5)
		frappe.db.set_value("Payment Entry", refund, "remarks", "Legacy refund")
		self.assertAlmostEqual(get_customer(self.customer)["spent"], ITEM_RATE * 1.5)

	def test_spent_by_month_is_a_full_year_oldest_first(self):
		pay_for(make_webshop_order(self.customer, self.item_code, submit=True))

		spent_by_month = get_customer(self.customer)["spent_by_month"]

		self.assertEqual(len(spent_by_month), SPEND_CHART_MONTHS)
		expected_labels = [
			formatdate(add_months(getdate(), -offset), "MMM")
			for offset in reversed(range(SPEND_CHART_MONTHS))
		]
		self.assertEqual([row["label"] for row in spent_by_month], expected_labels)
		self.assertAlmostEqual(spent_by_month[-1]["spent"], ITEM_RATE)
