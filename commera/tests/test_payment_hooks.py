# Copyright (c) 2026, company@bwhstudios.com and Contributors

import importlib
from unittest.mock import Mock, patch

import frappe
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from frappe.tests import IntegrationTestCase
from frappe.translate import print_language
from frappe.utils import add_to_date, get_year_ending, get_year_start, getdate, now_datetime
from frappe.utils.data import flt, money_in_words

from commera.api.storefront.browser_checkout import confirm_payment
from commera.checkout import payments as checkout_payments
from commera.checkout.charges import get_charge_amount, get_order_charge_lines
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.jobs import delete_old_draft_quotations, sync_pending_gateway_payments
from commera.checkout.payment_request import on_payment_request_update
from commera.checkout.placement import get_order_shopper, place_cod_order
from commera.checkout.review import validate_invoice_currency
from commera.checkout.session import (
	get_open_gateway_payment_request,
	save_cart_quotation,
	validate_cart_is_not_in_checkout,
)
from commera.commera_payment_gateways.doctype.gateway_payment_request.test_gateway_payment_request import (
	GATEWAY,
	configure_stripe_gateway,
	remove_stripe_gateway,
)
from commera.discounts.codes import add_code
from commera.discounts.usage import DiscountLimitError, add_usage
from commera.events.delivery import (
	RETRY_DELAYS_IN_MINUTES,
	retry_delivery,
	run_app_deliveries,
	run_due_deliveries,
)
from commera.events.order_events import on_sales_order_cancel, sweep_missed_cod_payments
from commera.events.outbox import fire_event
from commera.orders.invoicing import create_payment_entry
from commera.orders.refunds import cancel_shopper_order
from commera.platform.compat import get_company_account, make_sales_invoice
from commera.plugins.user import PLUGINS_USER
from commera.sdk.events import CommeraEvent
from commera.tests.test_admin_orders import make_shipping_rule
from commera.tests.test_cart_checkout import (
	commit_pending_payment_after_snapshot,
	deadlock_once_after,
	roll_back_retries_to_a_savepoint,
)

COMPANY = "Lifestyle Demo"
ITEM_GROUP = "Interior Accessories"
DEFAULT_CASH_ACCOUNT = "Cash - LSD"
CURRENCY = "INR"
FOREIGN_CURRENCY = "USD"
# A price list in the company currency keeps the fixture off the Currency Exchange table.
PRICE_LIST = "ZZ Payhook SAR Selling"
ITEM_RATE = 150.0
SHIPPING_AMOUNT = 25.0


CANCEL_REFUSAL = "Printful is already producing this order."


def refuse_cancel(sales_order, method=None):
	frappe.throw(f"{CANCEL_REFUSAL} ({sales_order.name})")


def set_sale_price_list(price_list: str | None):
	frappe.db.set_single_value("Commera Settings", "sale_price_list", price_list)
	frappe.clear_document_cache("Commera Settings", "Commera Settings")


def record_plugin_event(event):
	frappe.flags.commera_plugin_event_calls.append((event, frappe.session.user))


def raise_from_plugin_event(event):
	raise RuntimeError("an app's broken handler")


def fail_once_then_record(event):
	if not frappe.flags.commera_plugin_event_failed_once:
		frappe.flags.commera_plugin_event_failed_once = True
		raise RuntimeError("an app's flaky handler")
	record_plugin_event(event)


def patch_app_hooks(test_case, app_hooks: dict):
	"""Stand in for an installed plugin's hooks.py, leaving every other hook (doc_events included) untouched."""
	get_hooks = frappe.get_hooks

	def get_hooks_with_app(hook=None, *args, **kwargs):
		if hook in app_hooks:
			return app_hooks[hook]
		return get_hooks(hook, *args, **kwargs)

	hooks_patch = patch.object(frappe, "get_hooks", side_effect=get_hooks_with_app)
	hooks_patch.start()
	test_case.addCleanup(hooks_patch.stop)


class TestPaymentHookIdempotency(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# get_single hands back a copy older than another class's write, so save() throws TimestampMismatch.
		frappe.clear_cache()
		configure_stripe_gateway()
		cls.ensure_mode_of_payment()
		cls.ensure_price_list()
		cls.ensure_fiscal_year()

	@classmethod
	def tearDownClass(cls):
		super().tearDownClass()
		# The fixtures run outside the per-test rollback, so a fake-keyed gateway would stay enabled.
		frappe.db.rollback()
		remove_stripe_gateway()
		frappe.delete_doc(
			"Mode of Payment", GATEWAY, ignore_missing=True, ignore_permissions=True, force=True
		)
		frappe.db.commit()

	def setUp(self):
		StubStripeClient.reset()
		self.addCleanup(frappe.set_user, frappe.session.user)
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		# Cash on delivery checks the cart in the shopper's market: the store's lists.
		self.addCleanup(
			set_sale_price_list, frappe.db.get_single_value("Commera Settings", "sale_price_list")
		)
		set_sale_price_list(PRICE_LIST)

		self.item_code = self.create_item()
		self.customer = self.create_customer()
		self.contact_email = self.create_contact(self.customer)
		self.quotation = self.create_cart_quotation()
		self.payment_request = self.create_paid_payment_request(self.quotation)
		self.shopper = self.create_shopper_user(self.contact_email)

	# -- fixtures ---------------------------------------------------------------------------------

	@classmethod
	def ensure_mode_of_payment(cls):
		"""place_order throws unless a Mode of Payment shares the gateway's exact name."""
		if not frappe.db.exists("Mode of Payment", GATEWAY):
			frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": GATEWAY, "enabled": 1, "type": "Bank"}
			).insert(ignore_permissions=True)

		# get_default_bank_cash_account refuses to post a Payment Entry without this row.
		mode_of_payment = frappe.get_doc("Mode of Payment", GATEWAY)
		if not any(row.company == COMPANY for row in mode_of_payment.accounts):
			mode_of_payment.append("accounts", {"company": COMPANY, "default_account": DEFAULT_CASH_ACCOUNT})
			mode_of_payment.save(ignore_permissions=True)

	@classmethod
	def ensure_fiscal_year(cls):
		"""This site was never given one, and every submitted accounting document needs one."""
		year_start = get_year_start(getdate())
		if frappe.db.exists("Fiscal Year", {"year_start_date": year_start, "disabled": 0}):
			return
		frappe.get_doc(
			{
				"doctype": "Fiscal Year",
				"year": str(year_start.year),
				"year_start_date": year_start,
				"year_end_date": get_year_ending(getdate()),
			}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)

	@classmethod
	def ensure_price_list(cls):
		if frappe.db.exists("Price List", PRICE_LIST):
			return
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": PRICE_LIST,
				"currency": CURRENCY,
				"selling": 1,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)

	def create_item(self):
		item_code = f"ZZ-PAYHOOK-{frappe.generate_hash(length=8)}"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item_code,
				"item_name": "ZZ Payment Hook Item",
				"item_group": ITEM_GROUP,
				"stock_uom": "Nos",
				# Non-stock keeps the Sales Invoice off the stock ledger; the hook is what is under test.
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": PRICE_LIST,
				"price_list_rate": ITEM_RATE,
			}
		).insert(ignore_permissions=True)
		return item_code

	def create_customer(self):
		return (
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": f"ZZ Payhook Customer {frappe.generate_hash(length=8)}",
					"customer_type": "Individual",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def create_contact(self, customer):
		email_id = f"zz_payhook_{frappe.generate_hash(length=8)}@example.com"
		contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "ZZ Payhook",
				"email_ids": [{"email_id": email_id, "is_primary": 1}],
				"phone_nos": [{"phone": "+966500000000", "is_primary_phone": 1}],
				"links": [{"link_doctype": "Customer", "link_name": customer}],
			}
		).insert(ignore_permissions=True)
		self.contact_person = contact.name
		return email_id

	def create_cart_quotation(self, currency=CURRENCY, conversion_rate=1):
		quotation = frappe.new_doc("Quotation")
		quotation.update(
			{
				"quotation_to": "Customer",
				"party_name": self.customer,
				"company": COMPANY,
				"order_type": "Shopping Cart",
				"contact_person": self.contact_person,
				# The storefront stamps the shopper's login here; ownership checks read it back.
				"contact_email": self.contact_email,
				"currency": currency,
				"conversion_rate": conversion_rate,
				"selling_price_list": PRICE_LIST,
				"price_list_currency": CURRENCY,
				"plc_conversion_rate": 1,
				"items": [{"item_code": self.item_code, "qty": 2}],
			}
		)
		quotation.flags.ignore_permissions = True
		quotation.insert()
		return quotation

	def create_shopper_user(self, email_id):
		"""A real storefront login, so the checkout path can be driven under the shopper's own session."""
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email_id,
				"first_name": "ZZ Payhook Shopper",
				"user_type": "Website User",
				"send_welcome_email": 0,
			}
		)
		user.flags.ignore_permissions = True
		user.insert()
		return user.name

	def create_pending_payment_request(self, quotation, amount=None):
		payment_request = frappe.get_doc(
			{
				"doctype": "Gateway Payment Request",
				"gateway": GATEWAY,
				"amount": quotation.grand_total if amount is None else amount,
				"currency_code": quotation.currency,
				"company": COMPANY,
				"ref_doctype": "Quotation",
				"ref_docname": quotation.name,
				"customer_ref": quotation.party_name,
				"customer_email": self.contact_email,
			}
		).insert(ignore_permissions=True)
		StubStripeClient.pay(payment_request.order_ref)
		return payment_request

	def create_paid_payment_request(self, quotation):
		payment_request = frappe.get_doc(
			{
				"doctype": "Gateway Payment Request",
				"gateway": GATEWAY,
				"amount": quotation.grand_total,
				"currency_code": quotation.currency,
				"company": COMPANY,
				"ref_doctype": "Quotation",
				"ref_docname": quotation.name,
				"customer_ref": quotation.party_name,
				"customer_email": self.contact_email,
			}
		).insert(ignore_permissions=True)

		StubStripeClient.pay(payment_request.order_ref)
		# db_set, not save(), so flipping to Paid does not itself fire the hook under test.
		payment_request.db_set("status", "Paid", update_modified=False)
		payment_request.reload()
		return payment_request

	# -- queries ----------------------------------------------------------------------------------

	def submitted_sales_orders(self, quotation_name=None):
		return frappe.get_all(
			"Sales Order Item",
			filters={"prevdoc_docname": quotation_name or self.quotation.name, "docstatus": 1},
			pluck="parent",
			distinct=True,
		)

	def submitted_sales_invoices(self, sales_order):
		return frappe.get_all(
			"Sales Invoice Item",
			filters={"sales_order": sales_order, "docstatus": 1},
			pluck="parent",
			distinct=True,
		)

	def submitted_payment_entries(self, sales_invoice):
		return frappe.get_all(
			"Payment Entry Reference",
			filters={"reference_doctype": "Sales Invoice", "reference_name": sales_invoice, "docstatus": 1},
			pluck="parent",
			distinct=True,
		)

	# -- tests ------------------------------------------------------------------------------------

	def test_a_paid_payment_creates_one_sales_order_and_one_sales_invoice(self):
		on_payment_request_update(self.payment_request)

		sales_orders = self.submitted_sales_orders()
		self.assertEqual(len(sales_orders), 1)
		self.assertEqual(frappe.db.get_value("Quotation", self.quotation.name, "docstatus"), 1)

		sales_invoices = self.submitted_sales_invoices(sales_orders[0])
		self.assertEqual(len(sales_invoices), 1)

		payment_entries = self.submitted_payment_entries(sales_invoices[0])
		self.assertEqual(len(payment_entries), 1)
		self.assertEqual(
			frappe.db.get_value("Payment Entry", payment_entries[0], "reference_no"),
			self.payment_request.order_ref,
		)
		self.assertEqual(frappe.db.get_value("Payment Entry", payment_entries[0], "mode_of_payment"), GATEWAY)

	def create_cart_with_last_code_use(self):
		"""A cart priced while its code had one use left, which another order took before the webhook."""
		discount = frappe.get_doc(
			{
				"doctype": "Commera Discount",
				"title": f"ZZ Last Use {frappe.generate_hash(length=6)}",
				"discount_type": "Amount Off Order",
				"applies_to": "All Products",
				"value_type": "Fixed Amount",
				"value": 10,
				"currency": CURRENCY,
				"usage_limit": 1,
			}
		).insert(ignore_permissions=True)
		code = add_code(discount.name, f"zz{frappe.generate_hash(length=8)}")
		quotation = self.create_cart_quotation()
		quotation.custom_discount_codes = code
		quotation.save(ignore_permissions=True)
		self.assertEqual(flt(quotation.custom_code_order_discount), 10)
		add_usage({discount.name: 10}, {code}, 0)
		return quotation, discount.name

	def test_a_captured_payment_places_its_order_past_a_discount_limit_reached_meanwhile(self):
		quotation, discount = self.create_cart_with_last_code_use()

		on_payment_request_update(self.create_paid_payment_request(quotation))

		sales_orders = self.submitted_sales_orders(quotation.name)
		self.assertEqual(len(sales_orders), 1)
		self.assertEqual(frappe.db.get_value("Commera Discount", discount, "times_used"), 2)
		self.assertTrue(frappe.db.exists("Commera Discount Use", {"sales_order": sales_orders[0]}))
		notes = frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Sales Order", "reference_name": sales_orders[0]},
			pluck="content",
		)
		self.assertTrue(any("used up by other orders" in note for note in notes), notes)

	def test_an_unpaid_placement_is_still_refused_past_a_discount_limit(self):
		quotation, discount = self.create_cart_with_last_code_use()

		with self.assertRaisesRegex(DiscountLimitError, "used up by other orders"):
			checkout_payments.place_order(frappe.get_doc("Quotation", quotation.name), COD_PAYMENT_MODE)
		self.assertEqual(frappe.db.get_value("Commera Discount", discount, "times_used"), 1)

	def test_paid_wholesale_order_keeps_the_accepted_po_number(self):
		previous_b2b = frappe.db.get_single_value("Commera Settings", "b2b_enabled")
		self.addCleanup(frappe.db.set_single_value, "Commera Settings", "b2b_enabled", previous_b2b)
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		frappe.db.set_single_value("Commera Settings", "b2b_enabled", 1)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		frappe.db.set_value(
			"Customer", self.customer, "commera_b2b_status", "Approved", update_modified=False
		)
		self.quotation.db_set({"commera_is_wholesale": 1, "commera_b2b_po_no": "PO-800"})
		on_payment_request_update(self.payment_request)
		order = self.submitted_sales_orders()[0]
		self.assertEqual(frappe.db.get_value("Sales Order", order, "po_no"), "PO-800")
		invoice = self.submitted_sales_invoices(order)[0]
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice, "po_no"), "PO-800")

	def test_a_paid_order_is_due_on_its_order_date_on_the_header_and_every_line(self):
		on_payment_request_update(self.payment_request)

		self.assert_due_on_order_date(self.submitted_sales_orders()[0])

	def test_a_cod_order_is_due_on_its_order_date_on_the_header_and_every_line(self):
		self.assert_due_on_order_date(self.place_cod_order_for_cart().name)

	def assert_due_on_order_date(self, sales_order_name):
		# A drop-ship Purchase Order copies these into Required By and refuses to save without them.
		sales_order = frappe.get_doc("Sales Order", sales_order_name)
		order_date = getdate(sales_order.transaction_date)
		self.assertEqual(sales_order.delivery_date, order_date)
		self.assertEqual({item.delivery_date for item in sales_order.items}, {order_date})

	def test_a_duplicate_callback_does_not_create_a_second_order(self):
		"""A replayed webhook racing a confirm_payment poll must not bill the shopper twice."""
		on_payment_request_update(self.payment_request)
		first_sales_orders = self.submitted_sales_orders()

		# The replay carries the original Quotation reference; only the persisted docstatus can stop it.
		replayed = frappe.get_doc("Gateway Payment Request", self.payment_request.name)
		replayed.ref_doctype = "Quotation"
		replayed.ref_docname = self.quotation.name
		on_payment_request_update(replayed)

		# Without the docstatus guard the replay re-enters place_order, so running it unwrapped asserts it.
		self.assertEqual(self.submitted_sales_orders(), first_sales_orders)
		self.assertEqual(len(self.submitted_sales_orders()), 1)

		sales_invoices = self.submitted_sales_invoices(first_sales_orders[0])
		self.assertEqual(len(sales_invoices), 1)
		self.assertEqual(len(self.submitted_payment_entries(sales_invoices[0])), 1)

		# Any docstatus, so a half-finished replay that only got as far as a draft is still caught.
		self.assertEqual(frappe.db.count("Sales Order", {"customer": self.customer}), 1)
		self.assertEqual(frappe.db.count("Sales Invoice", {"customer": self.customer}), 1)

	def test_saving_the_request_as_paid_fires_the_hook_through_doc_events(self):
		"""Everything else calls the hook directly; this proves the hooks.py wiring reaches it."""
		payment_request = frappe.get_doc(
			{
				"doctype": "Gateway Payment Request",
				"gateway": GATEWAY,
				"amount": self.quotation.grand_total,
				"currency_code": self.quotation.currency,
				"company": COMPANY,
				"ref_doctype": "Quotation",
				"ref_docname": self.quotation.name,
				"customer_ref": self.quotation.party_name,
				"customer_email": self.contact_email,
			}
		).insert(ignore_permissions=True)
		StubStripeClient.pay(payment_request.order_ref)

		payment_request.status = "Paid"
		payment_request.save(ignore_permissions=True)

		self.assertEqual(len(self.submitted_sales_orders()), 1)
		self.assertEqual(payment_request.ref_doctype, "Sales Order")

	# -- currencies -----------------------------------------------------------------------------------

	def test_a_payment_in_another_currency_settles_the_invoice(self):
		"""The gateway charges the cart currency; the invoice owes in its party account's currency."""
		self.allow_multi_currency_invoices()
		quotation = self.create_cart_quotation(currency=FOREIGN_CURRENCY, conversion_rate=3)
		on_payment_request_update(self.create_paid_payment_request(quotation))

		sales_order = self.submitted_sales_orders(quotation.name)[0]
		sales_invoice = frappe.get_doc("Sales Invoice", self.submitted_sales_invoices(sales_order)[0])
		self.assertEqual(
			(sales_invoice.currency, sales_invoice.party_account_currency), (FOREIGN_CURRENCY, CURRENCY)
		)
		self.assertEqual((sales_invoice.status, sales_invoice.outstanding_amount), ("Paid", 0))

		payment_entry = frappe.get_doc("Payment Entry", self.submitted_payment_entries(sales_invoice.name)[0])
		self.assertEqual(payment_entry.paid_amount, flt(quotation.grand_total * 3))
		self.assertEqual(payment_entry.paid_to, DEFAULT_CASH_ACCOUNT)

	def test_full_foreign_payment_books_row_rounding_in_both_directions(self):
		for disabled in (0, 1):
			for rate, outstanding, receipt in ((1.01, 11.37, 11.36), (1.03, 11.58, 11.59)):
				with self.subTest(disabled=disabled, rate=rate):
					invoice = self.create_fractional_invoice(rate, disabled)
					self.assertEqual(invoice.outstanding_amount, outstanding)
					payment = create_payment_entry(invoice, GATEWAY, invoice.grand_total, None)
					invoice.reload()
					self.assertEqual((invoice.status, invoice.outstanding_amount), ("Paid", 0))
					self.assertEqual(payment.received_amount, receipt)
					self.assertEqual(payment.references[0].allocated_amount, outstanding)
					self.assertAlmostEqual(
						sum(row.amount for row in payment.deductions), outstanding - receipt
					)
					self.assertEqual((payment.difference_amount, payment.unallocated_amount), (0, 0))

	def test_partial_foreign_payment_keeps_converted_allocation(self):
		invoice = self.create_fractional_invoice(1.01, 1)
		payment = create_payment_entry(invoice, GATEWAY, 1, None)
		invoice.reload()
		self.assertEqual(payment.references[0].allocated_amount, 3.75)
		self.assertEqual(payment.received_amount, 3.75)
		self.assertEqual(invoice.outstanding_amount, 7.62)
		self.assertEqual(invoice.status, "Partly Paid")
		self.assertFalse(payment.deductions)

	def test_rounding_tolerance_stops_at_the_erpnext_allowance(self):
		"""120 rows may drift SAR 0.6, but ERPNext never lets a Sales Invoice drift past 0.5."""
		invoice = self.create_fractional_invoice(0.99, 1, rows=120, conversion_rate=3.7512)
		self.assertEqual(invoice.outstanding_amount, 445.2)
		payment = create_payment_entry(invoice, GATEWAY, flt(invoice.grand_total - 0.28, 2), None)
		invoice.reload()
		self.assertEqual((invoice.status, invoice.outstanding_amount), ("Partly Paid", 0.61))
		self.assertEqual(payment.received_amount, 444.59)
		self.assertFalse(payment.deductions)

	def test_advance_does_not_turn_a_partial_foreign_payment_into_settlement(self):
		invoice = self.create_fractional_invoice(1.01, 1, advance=1)
		self.assertEqual((invoice.total_advance, invoice.outstanding_amount), (1, 10.37))
		payment = create_payment_entry(invoice, GATEWAY, 2.03, None)
		invoice.reload()
		self.assertEqual((invoice.status, invoice.outstanding_amount), ("Partly Paid", 2.76))
		self.assertEqual(payment.received_amount, 7.61)
		self.assertFalse(payment.deductions)

	def test_foreign_overpayments_remain_customer_advances(self):
		for extra in (0.01, 1):
			with self.subTest(extra=extra):
				invoice = self.create_fractional_invoice(1.03, 1)
				charged = flt(invoice.grand_total + extra, 2)
				payment = create_payment_entry(invoice, GATEWAY, charged, None)
				invoice.reload()
				receipt = flt(charged * 3.75, 2)
				self.assertEqual((invoice.status, invoice.outstanding_amount), ("Paid", 0))
				self.assertEqual(payment.received_amount, receipt)
				self.assertEqual(payment.unallocated_amount, flt(receipt - 11.58, 2))
				self.assertEqual(payment.references[0].allocated_amount, 11.58)
				self.assertFalse(payment.deductions)
				self.assertEqual(payment.difference_amount, 0)

	def test_repeat_full_foreign_payment_on_part_paid_invoice_keeps_the_surplus(self):
		invoice = self.create_fractional_invoice(1.01, 1)
		create_payment_entry(invoice, GATEWAY, 1, None)
		invoice.reload()
		payment = create_payment_entry(invoice, GATEWAY, invoice.grand_total, None)
		invoice.reload()
		self.assertEqual((invoice.status, invoice.outstanding_amount), ("Paid", 0))
		self.assertEqual(payment.received_amount, 11.36)
		self.assertEqual(payment.unallocated_amount, 3.74)
		self.assertFalse(payment.deductions)

	def test_split_foreign_payments_that_add_up_settle_the_invoice(self):
		invoice = self.create_fractional_invoice(1.01, 1)
		create_payment_entry(invoice, GATEWAY, 1, None)
		invoice.reload()
		payment = create_payment_entry(invoice, GATEWAY, 2.03, None)
		invoice.reload()
		self.assertEqual((invoice.status, invoice.outstanding_amount), ("Paid", 0))
		self.assertEqual((payment.received_amount, payment.references[0].allocated_amount), (7.61, 7.62))
		self.assertEqual([row.amount for row in payment.deductions], [0.01])

	def test_foreign_checkout_needs_a_rounding_account_before_capture(self):
		self.allow_multi_currency_invoices()
		quotation = self.create_cart_quotation(currency=FOREIGN_CURRENCY, conversion_rate=3.75)
		validate_invoice_currency(quotation)
		with (
			patch("commera.checkout.review.get_rounding_account", return_value=None),
			self.assertRaisesRegex(frappe.ValidationError, "not available"),
		):
			validate_invoice_currency(quotation)

	def test_company_currency_checkout_needs_no_rounding_account(self):
		with patch("commera.checkout.review.get_rounding_account", return_value=None):
			validate_invoice_currency(self.quotation)

	def create_fractional_invoice(self, rate, disabled, advance=0, rows=3, conversion_rate=3.75):
		self.allow_multi_currency_invoices()
		invoice = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": COMPANY,
				"customer": self.customer,
				"currency": FOREIGN_CURRENCY,
				"conversion_rate": conversion_rate,
				"disable_rounded_total": disabled,
				"ignore_pricing_rule": 1,
				"items": [{"item_code": self.item_code, "qty": 1, "rate": rate} for _ in range(rows)],
			}
		)
		if advance:
			journal = frappe.get_doc(
				{
					"doctype": "Journal Entry",
					"company": COMPANY,
					"posting_date": getdate(),
					"accounts": [
						{"account": DEFAULT_CASH_ACCOUNT, "debit_in_account_currency": advance},
						{
							"account": get_company_account(COMPANY, "default_receivable_account"),
							"party_type": "Customer",
							"party": self.customer,
							"credit_in_account_currency": advance,
							"is_advance": "Yes",
						},
					],
				}
			).insert(ignore_permissions=True)
			journal.submit()
			invoice.allocate_advances_automatically = 0
			invoice.append(
				"advances",
				{
					"reference_type": "Journal Entry",
					"reference_name": journal.name,
					"reference_row": journal.accounts[1].name,
					"advance_amount": advance,
					"allocated_amount": advance,
				},
			)
		invoice.insert(ignore_permissions=True)
		invoice.submit()
		return invoice

	def test_a_payment_collected_in_another_currency_is_refused(self):
		"""The same number in another currency is another amount."""
		self.payment_request.db_set("currency_code", FOREIGN_CURRENCY, update_modified=False)

		with self.assertRaisesRegex(frappe.ValidationError, f"collected in {FOREIGN_CURRENCY}"):
			on_payment_request_update(self.payment_request)

		self.assertEqual(self.submitted_sales_orders(), [])

	def allow_multi_currency_invoices(self):
		fieldname = "allow_multi_currency_invoices_against_single_party_account"
		previous = frappe.db.get_single_value("Accounts Settings", fieldname)
		self.addCleanup(frappe.db.set_single_value, "Accounts Settings", fieldname, previous)
		frappe.db.set_single_value("Accounts Settings", fieldname, 1)

	# -- refund Payment Entry mirroring ----------------------------------------------------------------

	def create_refund_payment_entry(self, amount, mode_of_payment=GATEWAY):
		"""The outgoing entry a finance user raises to give the shopper their money back."""
		payment_entry = frappe.new_doc("Payment Entry")
		payment_entry.update(
			{
				"payment_type": "Pay",
				"company": COMPANY,
				"party_type": "Customer",
				"party": self.customer,
				"paid_from": DEFAULT_CASH_ACCOUNT,
				"paid_to": get_company_account(COMPANY, "default_receivable_account"),
				"paid_amount": amount,
				"received_amount": amount,
				"source_exchange_rate": 1,
				"target_exchange_rate": 1,
				"mode_of_payment": mode_of_payment,
				"reference_no": self.payment_request.order_ref,
				"reference_date": getdate(),
			}
		)
		payment_entry.flags.ignore_permissions = True
		payment_entry.insert()
		payment_entry.submit()
		return payment_entry

	def test_an_amended_refund_payment_entry_does_not_refund_a_second_time(self):
		"""Cancel+amend re-issues the entry as `<name>-1`, which the doc.name dedupe key never matched."""
		on_payment_request_update(self.payment_request)
		StubStripeClient.created_refunds.clear()

		payment_entry = self.create_refund_payment_entry(50)
		self.assertEqual(len(StubStripeClient.created_refunds), 1)

		payment_entry.cancel()
		amended = frappe.copy_doc(payment_entry)
		amended.amended_from = payment_entry.name
		amended.docstatus = 0
		amended.flags.ignore_permissions = True
		amended.insert()
		amended.submit()

		self.assertNotEqual(amended.name, payment_entry.name)
		self.assertEqual(len(StubStripeClient.created_refunds), 1)
		self.assertEqual(
			flt(frappe.db.get_value("Gateway Payment Request", self.payment_request.name, "refund_amount")),
			50.0,
		)

	def test_a_payment_entry_with_no_mode_of_payment_never_reaches_the_gateway(self):
		"""A blank mode plus a coincidentally matching reference_no used to refund real money."""
		on_payment_request_update(self.payment_request)
		StubStripeClient.created_refunds.clear()

		self.create_refund_payment_entry(50, mode_of_payment=None)

		self.assertEqual(StubStripeClient.created_refunds, [])
		self.assertEqual(
			flt(frappe.db.get_value("Gateway Payment Request", self.payment_request.name, "refund_amount")),
			0.0,
		)

	# -- the shopper's own session --------------------------------------------------------------------

	def test_a_shopper_confirming_their_own_payment_gets_a_sales_order_and_invoice(self):
		"""confirm_payment is whitelisted, so it runs as the shopper, who holds no accounting roles.

		A missing ignore_account_permission once let get_party_account reject the submit after capture.
		"""
		payment_request = self.create_pending_payment_request(self.quotation)

		frappe.set_user(self.shopper)
		result = confirm_payment(payment_request.name)

		self.assertEqual(result["status"], "Paid")
		sales_orders = self.submitted_sales_orders()
		self.assertEqual(len(sales_orders), 1)
		self.assertEqual(result["order_name"], sales_orders[0])

		sales_invoices = self.submitted_sales_invoices(sales_orders[0])
		self.assertEqual(len(sales_invoices), 1)
		self.assertEqual(len(self.submitted_payment_entries(sales_invoices[0])), 1)

	def test_a_confirm_that_lost_a_deadlock_after_placing_the_order_places_it_once(self):
		payment_request = self.create_pending_payment_request(self.quotation)
		roll_back_retries_to_a_savepoint(self)
		purchase_summary = deadlock_once_after(checkout_payments.purchase_summary)

		payment_request_class = type(payment_request)
		sync_status = payment_request_class.sync_status

		frappe.set_user(self.shopper)
		with (
			patch("commera.checkout.payments.purchase_summary", purchase_summary),
			patch.object(
				payment_request_class, "sync_status", autospec=True, side_effect=sync_status
			) as syncs,
		):
			result = confirm_payment(payment_request.name)

		# Synced twice: the retry found the request Pending again, so the first placement was rolled back.
		self.assertEqual(syncs.call_count, 2)
		self.assertEqual(purchase_summary.call_count, 2)
		self.assertEqual(result["status"], "Paid")
		self.assert_one_order_billed_once(result["order_name"])

	def test_a_confirm_racing_the_webhook_returns_the_order_the_webhook_placed(self):
		# What the confirm read before the webhook committed: the request still Pending against the cart.
		stale_request = frappe.get_doc("Gateway Payment Request", self.payment_request.name)
		stale_request.update(
			{"status": "Pending", "ref_doctype": "Quotation", "ref_docname": self.quotation.name}
		)
		on_payment_request_update(self.payment_request)
		webhook_order = self.submitted_sales_orders()[0]
		roll_back_retries_to_a_savepoint(self)
		stale_first = iter([stale_request])
		look_up = checkout_payments.get_gateway_payment_request
		get_gateway_payment_request = Mock(
			side_effect=lambda reference_id: next(stale_first, None) or look_up(reference_id)
		)

		frappe.set_user(self.shopper)
		with (
			patch("commera.checkout.payments.get_gateway_payment_request", get_gateway_payment_request),
			# The row lock after the gateway call is where MariaDB raises 1020 once the webhook has committed.
			patch.object(type(stale_request), "lock_row", side_effect=frappe.QueryDeadlockError),
		):
			result = confirm_payment(self.payment_request.name)

		self.assertEqual(result["status"], "Paid")
		self.assertEqual(result["order_name"], webhook_order)
		self.assert_one_order_billed_once(webhook_order)

	def test_a_confirm_that_keeps_losing_deadlocks_gives_up_after_three_attempts(self):
		roll_back_retries_to_a_savepoint(self)

		with (
			patch(
				"commera.checkout.payments.get_gateway_payment_request", side_effect=frappe.QueryDeadlockError
			) as get_gateway_payment_request,
			self.assertRaises(frappe.QueryDeadlockError),
		):
			confirm_payment(self.payment_request.name)

		self.assertEqual(get_gateway_payment_request.call_count, 3)
		self.assertEqual(self.submitted_sales_orders(), [])

	def assert_one_order_billed_once(self, sales_order):
		self.assertEqual(self.submitted_sales_orders(), [sales_order])
		self.assertEqual(frappe.db.count("Sales Order", {"customer": self.customer}), 1)
		sales_invoices = self.submitted_sales_invoices(sales_order)
		self.assertEqual(len(sales_invoices), 1)
		self.assertEqual(frappe.db.count("Sales Invoice", {"customer": self.customer}), 1)
		self.assertEqual(len(self.submitted_payment_entries(sales_invoices[0])), 1)
		self.assertEqual(frappe.db.count("Payment Entry", {"party": self.customer}), 1)

	def test_a_shopper_cannot_confirm_a_payment_that_is_not_theirs(self):
		payment_request = self.create_pending_payment_request(self.quotation)
		intruder = self.create_shopper_user(f"zz_intruder_{frappe.generate_hash(length=8)}@example.com")

		frappe.set_user(intruder)

		with self.assertRaises(frappe.PermissionError):
			confirm_payment(payment_request.name)

		self.assertEqual(self.submitted_sales_orders(), [])

	def test_a_cart_edited_after_the_session_opened_is_refused_not_shipped(self):
		"""ref_docname points at the live draft cart, so the shopper can keep editing it while paying."""
		payment_request = self.create_pending_payment_request(self.quotation)
		charged = payment_request.amount

		self.quotation.items[0].qty = 20
		self.quotation.flags.ignore_permissions = True
		self.quotation.save()
		self.assertGreater(self.quotation.grand_total, charged)

		frappe.set_user(self.shopper)

		with self.assertRaises(frappe.ValidationError):
			confirm_payment(payment_request.name)

		frappe.set_user("Administrator")
		self.assertEqual(self.submitted_sales_orders(), [])
		self.assertEqual(frappe.db.get_value("Quotation", self.quotation.name, "docstatus"), 0)

	def test_a_cod_confirmation_is_refused_while_a_gateway_session_is_open(self):
		"""payment_mode is a query-string parameter, so it is the shopper who chooses this branch."""
		self.create_pending_payment_request(self.quotation)
		frappe.db.set_single_value("Commera Settings", "cod_enabled", 1)

		frappe.set_user(self.shopper)

		with self.assertRaises(frappe.ValidationError):
			confirm_payment(self.quotation.name, payment_mode="COD")

		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Quotation", self.quotation.name, "docstatus"), 0)
		self.assertEqual(frappe.db.count("Sales Order", {"customer": self.customer}), 0)

	def test_cod_refuses_a_payment_seen_only_after_the_quotation_lock(self):
		self.payment_request.db_set("status", "Cancelled")
		frappe.db.set_single_value("Commera Settings", "cod_enabled", 1)
		frappe.set_user(self.shopper)
		commit_pending_payment_after_snapshot(self, self.quotation.name)

		with self.assertRaisesRegex(frappe.ValidationError, "already in progress"):
			confirm_payment(self.quotation.name, payment_mode="COD")

		self.assertEqual(frappe.db.get_value("Quotation", self.quotation.name, "docstatus"), 0)

	def test_the_payment_request_is_repointed_at_the_sales_order(self):
		on_payment_request_update(self.payment_request)

		reference = frappe.db.get_value(
			"Gateway Payment Request",
			self.payment_request.name,
			["ref_doctype", "ref_docname"],
			as_dict=True,
		)
		self.assertEqual(reference.ref_doctype, "Sales Order")
		self.assertEqual(reference.ref_docname, self.submitted_sales_orders()[0])

	def create_abandoned_payment_request(self, quotation):
		payment_request = self.create_pending_payment_request(quotation)
		session = StubStripeClient.sessions[payment_request.order_ref]
		session.payment_status, session.status, session.payment_intent = "unpaid", "open", None
		return payment_request

	def test_an_abandoned_checkout_releases_the_cart_instead_of_refusing_it(self):
		quotation = self.create_cart_quotation()
		payment_request = self.create_abandoned_payment_request(quotation)

		validate_cart_is_not_in_checkout(quotation.name)

		payment_request.reload()
		self.assertEqual(payment_request.status, "Cancelled")
		self.assertEqual(StubStripeClient.sessions[payment_request.order_ref].status, "expired")

	def test_a_cart_whose_payment_the_gateway_still_honours_stays_locked(self):
		quotation = self.create_cart_quotation()
		payment_request = self.create_pending_payment_request(quotation)

		with self.assertRaises(frappe.ValidationError) as raised:
			validate_cart_is_not_in_checkout(quotation.name)

		self.assertIn("already been paid", str(raised.exception))
		payment_request.reload()
		self.assertEqual(payment_request.status, "Paid")

	def test_a_released_cart_is_free_for_every_later_edit(self):
		quotation = self.create_cart_quotation()
		self.create_abandoned_payment_request(quotation)
		validate_cart_is_not_in_checkout(quotation.name)

		validate_cart_is_not_in_checkout(quotation.name)

		self.assertIsNone(get_open_gateway_payment_request(quotation.name))

	def test_a_paid_request_outranks_an_abandoned_one_on_the_same_cart(self):
		paid_request = self.create_paid_payment_request(self.quotation)
		self.create_abandoned_payment_request(self.quotation)

		self.assertEqual(get_open_gateway_payment_request(self.quotation.name), paid_request.name)

	def address_in_checkout(self, quotation):
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": self.customer,
				"address_type": "Shipping",
				"address_line1": "1 Olaya Street",
				"city": "Riyadh",
				"country": "Saudi Arabia",
				"links": [{"link_doctype": "Customer", "link_name": self.customer}],
			}
		).insert(ignore_permissions=True)
		quotation.db_set({"customer_address": address.name, "shipping_address_name": address.name})
		return address

	def test_an_address_save_does_not_call_the_gateway(self):
		quotation = self.create_cart_quotation()
		address = self.address_in_checkout(quotation)
		payment_request = self.create_abandoned_payment_request(quotation)
		with patch.object(type(payment_request), "release_if_unpaid") as release:
			address.country = "Germany"
			address.links = []
			address.save(ignore_permissions=True)
			release.assert_not_called()
		self.assertEqual(payment_request.reload().status, "Pending")

	def test_a_failed_address_save_keeps_the_gateway_session_open(self):
		quotation = self.create_cart_quotation()
		address = self.address_in_checkout(quotation)
		payment_request = self.create_abandoned_payment_request(quotation)
		address.country = ""
		with self.assertRaises(frappe.MandatoryError):
			address.save(ignore_permissions=True)
		self.assertEqual(StubStripeClient.sessions[payment_request.order_ref].status, "open")
		self.assertEqual(payment_request.reload().status, "Pending")

	def test_a_desk_sales_quotation_renders_the_current_address(self):
		quotation = self.create_cart_quotation()
		quotation.db_set("order_type", "Sales")
		address = self.address_in_checkout(quotation)
		self.create_pending_payment_request(quotation)
		address.city = "Dammam"
		address.save(ignore_permissions=True)

		quotation.reload().save(ignore_permissions=True)

		self.assertIn("Dammam", quotation.address_display)
		self.assertEqual(quotation.customer_address, address.name)

	# -- paid checkout ----------------------------------------------------------------------------

	def checkout_with_shipping(self):
		"""The cart as checkout start saves it: rendered address text and a 25 shipping charge."""
		address = self.address_in_checkout(self.quotation)
		rule = make_shipping_rule(SHIPPING_AMOUNT)
		rule.append("countries", {"country": "Saudi Arabia"})
		rule.save()
		quotation = frappe.get_doc("Quotation", self.quotation.name)
		quotation.shipping_rule = rule.name
		quotation.flags.ignore_permissions = True
		quotation.save()
		self.payment_request.db_set("amount", get_charge_amount(quotation))
		return quotation, address, rule

	def place_paid_cart(self, quotation):
		on_payment_request_update(self.payment_request.reload())
		sales_order = frappe.get_doc("Sales Order", self.submitted_sales_orders()[0])
		sales_invoice = frappe.get_doc("Sales Invoice", self.submitted_sales_invoices(sales_order.name)[0])
		self.assertEqual(
			(sales_order.grand_total, sales_order.address_display, sales_order.shipping_address),
			(quotation.grand_total, quotation.address_display, quotation.shipping_address),
		)
		self.assertEqual(sales_invoice.address_display, quotation.address_display)
		self.assertEqual(
			get_order_charge_lines(sales_order.name, sales_order.shipping_rule)["shipping"], SHIPPING_AMOUNT
		)
		return sales_order, sales_invoice

	def get_notes(self, sales_order):
		filters = {"reference_doctype": "Sales Order", "reference_name": sales_order.name}
		return frappe.get_all("Comment", {**filters, "comment_type": "Comment"}, pluck="content")

	def assert_links(self, address, *documents):
		for document in documents:
			self.assertEqual((document.customer_address, document.shipping_address_name), (address, address))

	def test_a_paid_order_keeps_its_address_links_and_shipping_rule(self):
		quotation, address, rule = self.checkout_with_shipping()

		sales_order, sales_invoice = self.place_paid_cart(quotation)

		self.assert_links(address.name, sales_order, sales_invoice)
		self.assertEqual((sales_order.shipping_rule, sales_invoice.shipping_rule), (rule.name, rule.name))
		self.assertEqual(self.get_notes(sales_order), [])

	def test_a_paid_order_survives_an_address_edit_and_unlink_after_capture(self):
		quotation, address, rule = self.checkout_with_shipping()
		address.country = "Germany"
		address.links = []
		address.save(ignore_permissions=True)

		sales_order, sales_invoice = self.place_paid_cart(quotation)

		# ERPNext refuses an address of another party, so only the accepted text stays.
		self.assert_links(None, sales_order, sales_invoice)
		self.assertFalse(sales_order.shipping_rule)
		[note] = self.get_notes(sales_order)
		self.assertIn(f"Address {address.name} was edited", note)
		self.assertIn(
			f"This order has no address link because Address {address.name} is no longer linked", note
		)
		self.assertIn("Set the delivery address on the Delivery Note", note)
		self.assertIn(f"Shipping Rule {rule.name} was not applied again", note)

	def test_a_paid_order_keeps_the_links_of_an_address_edited_after_capture(self):
		quotation, address, rule = self.checkout_with_shipping()
		address.country = "Germany"
		address.save(ignore_permissions=True)

		sales_order, sales_invoice = self.place_paid_cart(quotation)

		self.assert_links(address.name, sales_order, sales_invoice)
		self.assertFalse(sales_order.shipping_rule)
		[note] = self.get_notes(sales_order)
		self.assertIn(f"Address {address.name} was edited", note)
		self.assertIn(f"Shipping Rule {rule.name} no longer covers Germany", note)

	def test_a_paid_order_keeps_the_accepted_charge_when_the_rule_drops_the_country(self):
		quotation, address, rule = self.checkout_with_shipping()
		rule.set("countries", [{"country": "Germany"}])
		rule.save()

		sales_order, sales_invoice = self.place_paid_cart(quotation)

		self.assert_links(address.name, sales_order, sales_invoice)
		self.assertFalse(sales_order.shipping_rule)
		self.assertEqual(
			self.get_notes(sales_order),
			[
				"Placed as paid with the accepted addresses and totals. Check delivery: "
				f"Shipping Rule {rule.name} no longer covers Saudi Arabia."
			],
		)

	def test_a_paid_order_keeps_the_accepted_charge_when_the_rule_reprices(self):
		quotation, _address, rule = self.checkout_with_shipping()
		rule.conditions[0].shipping_amount = 40
		rule.save()

		sales_order, _sales_invoice = self.place_paid_cart(quotation)

		self.assertFalse(sales_order.shipping_rule)
		self.assertIn("now charges a different amount", self.get_notes(sales_order)[0])

	def test_a_paid_order_is_placed_when_its_address_was_deleted(self):
		quotation, address, _rule = self.checkout_with_shipping()
		frappe.db.delete("Dynamic Link", {"parenttype": "Address", "parent": address.name})
		frappe.db.delete("Address", address.name)

		sales_order, _sales_invoice = self.place_paid_cart(quotation)

		self.assertEqual((sales_order.customer_address, sales_order.shipping_address_name), (None, None))
		self.assertIn(
			f"This order has no address link because Address {address.name} was deleted",
			self.get_notes(sales_order)[0],
		)

	def test_a_paid_order_is_placed_when_the_shipping_rule_check_fails(self):
		quotation, address, rule = self.checkout_with_shipping()

		with patch.object(type(rule), "apply", side_effect=RuntimeError("rule")):
			sales_order, _sales_invoice = self.place_paid_cart(quotation)

		self.assert_links(address.name, sales_order)
		self.assertFalse(sales_order.shipping_rule)
		self.assertIn(f"Shipping Rule {rule.name} could not be checked", self.get_notes(sales_order)[0])

	def test_a_failed_change_note_does_not_undo_a_paid_order(self):
		quotation, address, _rule = self.checkout_with_shipping()
		address.city = "Dammam"
		address.save(ignore_permissions=True)

		with patch("commera.checkout.paid_checkout.escape_html", side_effect=RuntimeError("note")):
			sales_order, _sales_invoice = self.place_paid_cart(quotation)

		self.assertEqual(sales_order.docstatus, 1)

	def test_a_paid_order_is_placed_in_the_language_of_its_cart(self):
		self.quotation.db_set("language", "ar")
		link_languages = []
		system_language = frappe.local.lang
		self.run_enqueued_jobs_now()

		with patch(
			"commera.emails.notifications.get_order_link",
			side_effect=lambda doc: link_languages.append(frappe.local.lang),
		):
			on_payment_request_update(self.payment_request)

		sales_order = frappe.get_doc("Sales Order", self.submitted_sales_orders()[0])
		with print_language("ar"):
			arabic_words = money_in_words(sales_order.rounded_total, sales_order.currency)
		self.assertNotEqual(arabic_words, money_in_words(sales_order.rounded_total, sales_order.currency))
		self.assertEqual(sales_order.in_words, arabic_words)
		self.assertEqual(link_languages, ["ar"])
		self.assertEqual(frappe.local.lang, system_language)

	# -- pending payment sweep --------------------------------------------------------------------

	def sweep_pending_gateway_payments(self):
		# The job commits per request, and inside a test that commit would escape the rollback.
		with patch.object(frappe.db, "commit"):
			sync_pending_gateway_payments()

	def age_payment_request(self, payment_request, minutes):
		"""Push a request back past the settle floor, which is what the sweep filters on."""
		frappe.db.set_value(
			"Gateway Payment Request",
			payment_request.name,
			"creation",
			add_to_date(now_datetime(), minutes=-minutes),
			update_modified=False,
		)

	def test_the_old_cart_cleanup_keeps_a_cart_whose_payment_is_still_open(self):
		paying = self.create_cart_quotation()
		self.create_pending_payment_request(paying)
		abandoned = self.create_cart_quotation()
		for quotation in (paying, abandoned):
			frappe.db.set_value(
				"Quotation",
				quotation.name,
				"creation",
				add_to_date(now_datetime(), hours=-7),
				update_modified=False,
			)

		delete_old_draft_quotations()

		self.assertTrue(frappe.db.exists("Quotation", paying.name))
		self.assertFalse(frappe.db.exists("Quotation", abandoned.name))

	def test_the_sweep_places_an_order_the_shopper_never_came_back_to_confirm(self):
		quotation = self.create_cart_quotation()
		payment_request = self.create_pending_payment_request(quotation)
		self.age_payment_request(payment_request, minutes=30)

		self.sweep_pending_gateway_payments()

		self.assertEqual(
			frappe.db.get_value("Gateway Payment Request", payment_request.name, "status"), "Paid"
		)
		self.assertEqual(frappe.db.get_value("Quotation", quotation.name, "docstatus"), 1)
		self.assertEqual(len(self.submitted_sales_orders(quotation.name)), 1)

	def test_the_sweep_leaves_a_request_too_new_to_have_settled_alone(self):
		"""A shopper still on the gateway's own page reads Pending; touching it buys nothing."""
		quotation = self.create_cart_quotation()
		payment_request = self.create_pending_payment_request(quotation)

		self.sweep_pending_gateway_payments()

		self.assertEqual(
			frappe.db.get_value("Gateway Payment Request", payment_request.name, "status"), "Pending"
		)
		self.assertEqual(self.submitted_sales_orders(quotation.name), [])

	def test_the_sweep_leaves_a_request_older_than_the_lookback_alone(self):
		quotation = self.create_cart_quotation()
		payment_request = self.create_pending_payment_request(quotation)
		self.age_payment_request(payment_request, minutes=60 * 24)

		self.sweep_pending_gateway_payments()

		self.assertEqual(
			frappe.db.get_value("Gateway Payment Request", payment_request.name, "status"), "Pending"
		)

	def test_one_unreachable_gateway_session_does_not_strand_the_rest_of_the_sweep(self):
		unreachable_quotation = self.create_cart_quotation()
		unreachable_request = self.create_pending_payment_request(unreachable_quotation)
		# The fake transport raises for a session it never issued, as an expired reference does.
		frappe.db.set_value("Gateway Payment Request", unreachable_request.name, "order_ref", "cs_test_gone")
		# Strictly older, so the sweep's oldest-first ordering reaches it before the healthy one.
		self.age_payment_request(unreachable_request, minutes=60)

		healthy_quotation = self.create_cart_quotation()
		healthy_request = self.create_pending_payment_request(healthy_quotation)
		self.age_payment_request(healthy_request, minutes=30)

		self.sweep_pending_gateway_payments()

		self.assertEqual(
			frappe.db.get_value("Gateway Payment Request", unreachable_request.name, "status"), "Pending"
		)
		self.assertEqual(
			frappe.db.get_value("Gateway Payment Request", healthy_request.name, "status"), "Paid"
		)
		self.assertEqual(len(self.submitted_sales_orders(healthy_quotation.name)), 1)
		self.assertTrue(
			frappe.get_all("Error Log", {"reference_name": unreachable_request.name}, limit=1),
			"the failing request must be logged, not swallowed",
		)

	# -- app events --------------------------------------------------------------------------------

	def plugin_events(self, sales_order):
		return sorted(
			frappe.get_all(
				"Commera Event",
				{"reference_doctype": "Sales Order", "reference_name": sales_order},
				pluck="event",
			)
		)

	def delivery(self, sales_order, event, app="commera"):
		return frappe.get_all(
			"Commera Event Delivery",
			filters={"parent": f"{sales_order}-{event}", "app": app},
			fields=["name", "status", "attempts", "next_retry_at", "last_error"],
		)[0]

	def queued_app_jobs(self, enqueue):
		return [call.kwargs for call in enqueue.call_args_list if call.args[:1] == (run_app_deliveries,)]

	def record_plugin_events(self):
		frappe.flags.commera_plugin_event_calls = []
		self.addCleanup(frappe.flags.pop, "commera_plugin_event_calls", None)
		return frappe.flags.commera_plugin_event_calls

	def place_cod_order_for_cart(self):
		from commera.checkout.approval import approve_cod, get_cod_total_key
		from commera.checkout.cod import COD_PAYMENT_MODE
		from commera.checkout.totals import get_payable_total

		frappe.db.set_single_value("Commera Settings", "cod_enabled", 1)
		# A delivery is placed only to the shopper's own billing and shipping addresses.
		if not self.quotation.customer_address:
			self.address_in_checkout(self.quotation)
		approve_cod(self.quotation, get_payable_total(self.quotation, COD_PAYMENT_MODE))
		self.addCleanup(frappe.cache.delete_value, get_cod_total_key(self.quotation.name))
		return place_cod_order(self.quotation.name)

	def test_only_saving_a_new_cart_quotation_reports_a_checkout(self):
		quotation = frappe.copy_doc(self.quotation)
		with patch("commera.checkout.session.telemetry.capture") as capture:
			save_cart_quotation(quotation)
			save_cart_quotation(quotation)

		capture.assert_called_once_with("checkout_started")

	def test_a_failed_payment_reports_its_gateway_once(self):
		payment_request = self.create_pending_payment_request(self.create_cart_quotation())
		with patch("commera.checkout.payment_request.telemetry.capture") as capture:
			payment_request.status = "Not Paid"
			payment_request.save(ignore_permissions=True)
			payment_request.reload().save(ignore_permissions=True)

		capture.assert_called_once_with("checkout_payment_failed", {"provider": "stripe"})

	def test_a_cancelled_payment_reports_no_failure(self):
		payment_request = self.create_pending_payment_request(self.create_cart_quotation())
		with patch("commera.checkout.payment_request.telemetry.capture") as capture:
			payment_request.status = "Cancelled"
			payment_request.save(ignore_permissions=True)

		capture.assert_not_called()

	def test_a_paid_order_reports_its_gateway(self):
		with patch("commera.checkout.placement.telemetry.capture") as capture:
			on_payment_request_update(self.payment_request)

		capture.assert_called_once_with("order_received", {"payment_mode": "stripe"})

	def test_a_cod_order_reports_cod(self):
		with patch("commera.checkout.placement.telemetry.capture") as capture:
			self.place_cod_order_for_cart()

		capture.assert_called_once_with("order_received", {"payment_mode": "cod"})

	def test_a_refused_cod_order_reports_nothing(self):
		frappe.db.set_single_value("Commera Settings", "cod_enabled", 0)
		with (
			patch("commera.checkout.placement.telemetry.capture") as capture,
			self.assertRaises(frappe.ValidationError),
		):
			place_cod_order(self.quotation.name)
		capture.assert_not_called()

	def test_a_paid_order_queues_placed_then_paid_once_after_commit(self):
		patch_app_hooks(
			self,
			{
				"commera_events": {
					"order_placed": [f"{__name__}.record_plugin_event"],
					"order_paid": [f"{__name__}.record_plugin_event"],
				}
			},
		)
		with patch.object(frappe, "enqueue") as enqueue:
			on_payment_request_update(self.payment_request)
			sales_order = self.submitted_sales_orders()[0]
			frappe.local.message_log = []
			fire_event("order_paid", "Sales Order", sales_order)

		self.assertEqual(frappe.local.message_log, [], "a repeat must not pop an error at the user")
		self.assertEqual(self.plugin_events(sales_order), ["order_paid", "order_placed"])
		job = {
			"lane": "commera",
			"reference_doctype": "Sales Order",
			"reference_name": sales_order,
			"lane_event": None,
			"job_id": f"commera-plugin-events::commera::Sales Order::{sales_order}",
			"deduplicate": True,
			"enqueue_after_commit": True,
		}
		self.assertEqual(self.queued_app_jobs(enqueue), [job, job], "one job per event, none for the repeat")

	def test_an_event_no_app_listens_to_is_recorded_but_queues_nothing(self):
		patch_app_hooks(self, {"commera_events": {"order_placed": []}})
		with patch.object(frappe, "enqueue") as enqueue:
			sales_order = self.place_cod_order_for_cart()

		self.assertEqual(self.plugin_events(sales_order.name), ["order_placed"])
		self.assertFalse(
			frappe.db.exists("Commera Event Delivery", {"parent": f"{sales_order.name}-order_placed"})
		)
		self.assertEqual(self.queued_app_jobs(enqueue), [])

	def test_a_cod_order_is_paid_only_once_its_invoice_is_settled(self):
		sales_order = self.place_cod_order_for_cart()
		self.assertEqual(self.plugin_events(sales_order.name), ["order_placed"])

		sales_order.flags.ignore_permissions = True
		sales_order.submit()
		sales_invoice = make_sales_invoice(sales_order.name, ignore_permissions=True)
		sales_invoice.flags.ignore_permissions = True
		sales_invoice.insert()
		sales_invoice.submit()
		half = flt(sales_invoice.outstanding_amount) / 2

		create_payment_entry(sales_invoice, GATEWAY, half, None)
		self.assertEqual(self.plugin_events(sales_order.name), ["order_placed"])

		sales_invoice.reload()
		create_payment_entry(sales_invoice, GATEWAY, sales_invoice.outstanding_amount, None)

		self.assertEqual(self.plugin_events(sales_order.name), ["order_paid", "order_placed"])

	def test_a_fully_discounted_order_is_billed_and_paid_at_placement(self):
		quotation = self.create_cart_quotation()
		quotation.apply_discount_on = "Grand Total"
		quotation.additional_discount_percentage = 100
		quotation.save()
		self.assertEqual(flt(quotation.grand_total), 0)

		on_payment_request_update(self.create_paid_payment_request(quotation))

		sales_order = self.submitted_sales_orders(quotation.name)[0]
		self.assertEqual(self.plugin_events(sales_order), ["order_paid", "order_placed"])
		self.assertEqual(len(self.submitted_sales_invoices(sales_order)), 1)

	def submit_invoice_for(self, sales_order, qty):
		sales_invoice = make_sales_invoice(sales_order.name, ignore_permissions=True)
		sales_invoice.items[0].qty = qty
		sales_invoice.flags.ignore_permissions = True
		sales_invoice.insert()
		sales_invoice.submit()
		return sales_invoice

	def test_a_cod_order_billed_in_two_invoices_is_paid_only_when_both_are(self):
		sales_order = self.place_cod_order_for_cart()
		sales_order.flags.ignore_permissions = True
		sales_order.submit()
		first_invoice = self.submit_invoice_for(sales_order, qty=1)
		second_invoice = self.submit_invoice_for(sales_order, qty=1)

		create_payment_entry(first_invoice, GATEWAY, first_invoice.outstanding_amount, None)
		self.assertEqual(self.plugin_events(sales_order.name), ["order_placed"])

		create_payment_entry(second_invoice, GATEWAY, second_invoice.outstanding_amount, None)
		self.assertEqual(self.plugin_events(sales_order.name), ["order_paid", "order_placed"])

	def test_the_hourly_sweep_fires_paid_for_a_settled_cod_order_the_payment_hook_missed(self):
		patch_app_hooks(self, {"commera_events": {"order_paid": []}})
		sales_order = self.place_cod_order_for_cart()
		sales_order.flags.ignore_permissions = True
		sales_order.submit()
		sales_invoice = self.submit_invoice_for(sales_order, qty=2)
		with patch("commera.commera_payment_gateways.payment_entry.on_payment_entry_submit"):
			create_payment_entry(sales_invoice, GATEWAY, sales_invoice.outstanding_amount, None)
		self.assertEqual(self.plugin_events(sales_order.name), ["order_placed"])

		sweep_missed_cod_payments()
		sweep_missed_cod_payments()

		self.assertEqual(self.plugin_events(sales_order.name), ["order_paid", "order_placed"])

	def test_the_hourly_sweep_does_not_refire_paid_after_event_log_clearing(self):
		patch_app_hooks(self, {"commera_events": {"order_paid": []}})
		sales_order = self.place_cod_order_for_cart()
		sales_order.flags.ignore_permissions = True
		sales_order.submit()
		sales_invoice = self.submit_invoice_for(sales_order, qty=2)
		create_payment_entry(sales_invoice, GATEWAY, sales_invoice.outstanding_amount, None)
		self.assertEqual(self.plugin_events(sales_order.name), ["order_paid", "order_placed"])

		frappe.db.delete("Commera Event", {"reference_name": sales_order.name, "event": "order_paid"})
		sweep_missed_cod_payments()

		self.assertEqual(self.plugin_events(sales_order.name), ["order_placed"])

	def test_an_app_before_cancel_refusal_reaches_the_user_without_an_error_log(self):
		doc_events = frappe.get_doc_hooks()
		sales_order_events = doc_events.get("Sales Order", {})
		doc_events_patch = patch.object(
			frappe.local,
			"doc_events_hooks",
			{
				**doc_events,
				"Sales Order": {
					**sales_order_events,
					"before_cancel": [
						*sales_order_events.get("before_cancel", []),
						f"{__name__}.refuse_cancel",
					],
				},
			},
		)
		doc_events_patch.start()
		self.addCleanup(doc_events_patch.stop)
		sales_order = self.place_cod_order_for_cart()
		log_filters = {"reference_name": sales_order.name}
		existing_logs = set(frappe.get_all("Error Log", log_filters, pluck="name"))

		frappe.set_user(self.shopper)
		with self.assertRaises(frappe.ValidationError) as raised:
			cancel_shopper_order(sales_order.name)
		frappe.set_user("Administrator")

		self.assertIn(f"{CANCEL_REFUSAL} ({sales_order.name})", str(raised.exception))
		self.assertNotEqual(frappe.db.get_value("Sales Order", sales_order.name, "docstatus"), 2)
		self.assertFalse(
			set(frappe.get_all("Error Log", log_filters, pluck="name")) - existing_logs,
			"a refusal is the app's answer, not a failure to log",
		)

	def run_enqueued_jobs_now(self):
		"""Route jobs through the real frappe.enqueue, run inline, so its own keywords can't swallow the job's."""
		enqueue = frappe.enqueue

		def enqueue_now(method, *args, **kwargs):
			kwargs.update(now=True, enqueue_after_commit=False)
			return enqueue(method, *args, **kwargs)

		for enqueue_patch in (
			patch.object(frappe, "enqueue", side_effect=enqueue_now),
			# The job commits per handler; inside a test that would escape the rollback.
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback"),
		):
			enqueue_patch.start()
			self.addCleanup(enqueue_patch.stop)

	def add_handler_to_app(self, app: str, handler) -> str:
		"""Stand in for a handler shipped by another installed plugin; frappe.get_attr refuses unknown apps."""
		attribute = f"commera_test_{handler.__name__}"
		handler_patch = patch.object(importlib.import_module(app), attribute, handler, create=True)
		handler_patch.start()
		self.addCleanup(handler_patch.stop)
		return f"{app}.{attribute}"

	def test_a_cancelled_webshop_order_is_announced_once(self):
		patch_app_hooks(self, {"commera_events": {"order_cancelled": [f"{__name__}.record_plugin_event"]}})
		calls = self.record_plugin_events()
		self.run_enqueued_jobs_now()
		sales_order = self.place_cod_order_for_cart()

		frappe.set_user(self.shopper)
		cancel_shopper_order(sales_order.name)
		frappe.set_user("Administrator")
		on_sales_order_cancel(frappe.get_doc("Sales Order", sales_order.name))

		self.assertEqual(
			[(event.name, event.reference_name) for event, user in calls],
			[("order_cancelled", sales_order.name)],
		)

	def test_an_installed_app_hears_placed_then_paid_through_the_real_queue(self):
		patch_app_hooks(
			self,
			{
				"commera_events": {
					"order_placed": [f"{__name__}.record_plugin_event"],
					"order_paid": [f"{__name__}.record_plugin_event"],
				}
			},
		)
		calls = self.record_plugin_events()
		self.run_enqueued_jobs_now()

		on_payment_request_update(self.payment_request)

		sales_order = self.submitted_sales_orders()[0]
		self.assertEqual(
			[(event.name, event.reference_name, user) for event, user in calls],
			[("order_placed", sales_order, PLUGINS_USER), ("order_paid", sales_order, PLUGINS_USER)],
		)
		placed = calls[0][0]
		self.assertIsInstance(placed, CommeraEvent)
		self.assertEqual(
			(placed.id, placed.reference_doctype, placed.reference_name),
			(f"{sales_order}-order_placed", "Sales Order", sales_order),
		)
		self.assertEqual(
			placed.data,
			{
				"customer": self.customer,
				"currency": CURRENCY,
				"grand_total": self.quotation.grand_total,
				"payment_mode": GATEWAY,
				"docstatus": 1,
				"shipping_address": None,
				"discounts": [],
			},
		)
		self.assertEqual(placed.created_at, frappe.db.get_value("Commera Event", placed.id, "creation"))
		self.assertEqual(self.delivery(sales_order, "order_placed").status, "Done")
		self.assertEqual(self.delivery(sales_order, "order_paid").status, "Done")

	def test_an_app_never_hears_paid_before_its_placed_handler_succeeds(self):
		patch_app_hooks(
			self,
			{
				"commera_events": {
					"order_placed": [f"{__name__}.fail_once_then_record"],
					"order_paid": [f"{__name__}.record_plugin_event"],
				}
			},
		)
		calls = self.record_plugin_events()
		self.addCleanup(frappe.flags.pop, "commera_plugin_event_failed_once", None)
		self.run_enqueued_jobs_now()

		on_payment_request_update(self.payment_request)

		sales_order = self.submitted_sales_orders()[0]
		placed = self.delivery(sales_order, "order_placed")
		paid = self.delivery(sales_order, "order_paid")
		self.assertEqual(calls, [])
		self.assertEqual((placed.status, placed.attempts), ("Queued", 1))
		self.assertEqual((paid.status, paid.attempts), ("Queued", 0))

		with self.freeze_time(placed.next_retry_at):
			run_due_deliveries()

		# A gateway call commits mid-checkout, so earlier tests can leave due deliveries the sweep also runs.
		self.assertEqual(
			[event.name for event, user in calls if event.reference_name == sales_order],
			["order_placed", "order_paid"],
		)

	def test_a_failing_app_is_retried_on_schedule_then_failed_without_holding_up_another(self):
		broken_handler = self.add_handler_to_app("frappe", raise_from_plugin_event)
		patch_app_hooks(
			self, {"commera_events": {"order_placed": [broken_handler, f"{__name__}.record_plugin_event"]}}
		)
		calls = self.record_plugin_events()
		self.run_enqueued_jobs_now()

		placed_at = now_datetime()
		sales_order = self.place_cod_order_for_cart().name
		broken = self.delivery(sales_order, "order_placed", app="frappe")
		self.assertEqual(broken.attempts, 1)
		self.assertGreaterEqual(
			broken.next_retry_at, add_to_date(placed_at, minutes=RETRY_DELAYS_IN_MINUTES[0])
		)
		self.assertLessEqual(
			broken.next_retry_at, add_to_date(now_datetime(), minutes=RETRY_DELAYS_IN_MINUTES[0])
		)

		with self.freeze_time(add_to_date(broken.next_retry_at, seconds=-1)):
			run_due_deliveries()
		self.assertEqual(self.delivery(sales_order, "order_placed", app="frappe").attempts, 1, "not due yet")

		for delay in RETRY_DELAYS_IN_MINUTES[1:]:
			retried_at = broken.next_retry_at
			with self.freeze_time(retried_at):
				run_due_deliveries()
			broken = self.delivery(sales_order, "order_placed", app="frappe")
			self.assertEqual(
				(broken.status, broken.next_retry_at), ("Queued", add_to_date(retried_at, minutes=delay))
			)

		with self.freeze_time(broken.next_retry_at):
			run_due_deliveries()

		broken = self.delivery(sales_order, "order_placed", app="frappe")
		self.assertEqual((broken.status, broken.attempts, broken.next_retry_at), ("Failed", 6, None))
		self.assertEqual(frappe.get_doc("Error Log", broken.last_error).reference_name, sales_order)
		self.assertEqual(self.delivery(sales_order, "order_placed").status, "Done")
		self.assertEqual(
			len([event for event, user in calls if event.reference_name == sales_order]),
			1,
			"the healthy app ran once and was never retried",
		)

	def test_a_failed_delivery_runs_again_when_staff_retry_it(self):
		self.add_handler_to_app("frappe", raise_from_plugin_event)
		handler = self.add_handler_to_app("frappe", record_plugin_event)
		patch_app_hooks(
			self, {"commera_events": {"order_placed": ["frappe.commera_test_raise_from_plugin_event"]}}
		)
		calls = self.record_plugin_events()
		self.run_enqueued_jobs_now()
		sales_order = self.place_cod_order_for_cart().name
		failed = self.delivery(sales_order, "order_placed", app="frappe")
		frappe.db.set_value("Commera Event Delivery", failed.name, {"status": "Failed", "attempts": 6})
		frappe.db.set_value("Commera Event Delivery", failed.name, "handler", handler)

		frappe.set_user(self.shopper)
		with self.assertRaises(frappe.PermissionError):
			retry_delivery(failed.name)
		frappe.set_user("Administrator")
		retry_delivery(failed.name)

		retried = self.delivery(sales_order, "order_placed", app="frappe")
		self.assertEqual((retried.status, retried.attempts), ("Done", 7))
		self.assertEqual([event.id for event, user in calls], [f"{sales_order}-order_placed"])

	def test_webhook_and_staff_syncs_attribute_order_owner_to_shopper(self):
		on_payment_request_update(self.payment_request)
		sales_order = self.submitted_sales_orders()[0]
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "owner"), self.shopper)

		staff = self.create_shopper_user(f"staff-{frappe.generate_hash(length=6)}@example.com")
		frappe.set_user(staff)
		self.assertEqual(get_order_shopper(self.quotation), self.shopper)

		guest_cart = frappe._dict(custom_guest_cart_key="guest-token", contact_email=self.contact_email)
		self.assertIsNone(get_order_shopper(guest_cart))

	def test_purchase_summaries_use_locking_reads_for_concurrent_orders(self):
		sales_order = self.place_cod_order_for_cart()
		original_get_doc = frappe.get_doc
		original_get_value = frappe.db.get_value
		seen_get_doc = []
		seen_get_value = []

		def spy_get_doc(*args, **kwargs):
			seen_get_doc.append((args, kwargs))
			return original_get_doc(*args, **kwargs)

		def spy_get_value(*args, **kwargs):
			seen_get_value.append((args, kwargs))
			return original_get_value(*args, **kwargs)

		with (
			patch.object(frappe, "get_doc", side_effect=spy_get_doc),
			patch.object(frappe.db, "get_value", side_effect=spy_get_value),
		):
			paid_pr = frappe._dict(ref_doctype="Sales Order", ref_docname=sales_order.name)
			checkout_payments.purchase_summary(paid_pr)
			checkout_payments.quotation_purchase_summary(self.quotation.name)

		so_doc_calls = [kw for args, kw in seen_get_doc if args[:2] == ("Sales Order", sales_order.name)]
		self.assertEqual(len(so_doc_calls), 2)
		self.assertTrue(all(kw.get("for_update") is True for kw in so_doc_calls))
		soi_calls = [kw for args, kw in seen_get_value if args and args[0] == "Sales Order Item"]
		self.assertTrue(any(kw.get("for_update") is True for kw in soi_calls))
