# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Real-DB integration and concurrency tests for gift card checkout redemption, holds, refunds, and invoices.

from __future__ import annotations

import threading
from unittest.mock import patch

import frappe
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from frappe.tests import IntegrationTestCase
from frappe.utils.data import add_days, add_to_date, cint, flt, now_datetime, today

from commera.checkout.approval import get_checkout_version
from commera.checkout.charges import get_charge_amount
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.refusals import CheckoutPriceChangedError
from commera.checkout.totals import get_checkout_summary
from commera.commera.doctype.commera_cart.commera_cart import (
	clear_ordered_cart,
	get_session_cart,
)
from commera.discounts.codes import add_code
from commera.gift_cards import ledger
from commera.gift_cards.accounting import ensure_gift_card_accounting
from commera.gift_cards.products import create_gift_card_product
from commera.platform.compat import get_company_account
from commera.platform.roles import COMMERA_ADMIN
from commera.sdk import cart as cart_sdk

disable_gift_card = ledger.disable
freeze_gift_card = ledger.freeze
issue_gift_card = ledger.issue


def add_gift_card_to_session_cart(code: str) -> dict:
	return cart_sdk.apply_code(code, kind="gift_card")


from commera.platform.store_config import get_store_company, get_store_currency
from commera.sdk import checkout as checkout_sdk
from commera.tests import test_cart_checkout, test_plugin_events
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_market_payment_methods import make_gateway
from commera.tests.test_order_access import make_staff_user
from commera.tests.test_sdk_checkout import BILLING_ADDRESS

TEST_GATEWAY = "ZZ GC Split Gateway"


class GiftCardCheckoutBase(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper
	create_item = test_cart_checkout.TestCartCheckout.create_item
	list_item = test_plugin_events.TestPluginEvents.list_item

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_fiscal_year()
		settings = frappe.get_cached_doc("Commera Settings")
		cls.company = get_store_company()
		cls.currency = get_store_currency(cls.company)
		cls.default_price_list = settings.get_default_price_list()
		cls.sale_price_list = settings.get_sale_price_list()
		cls.warehouse = settings.ecommerce_warehouse
		cls.ensure_test_gateway_mode()

	@classmethod
	def tearDownClass(cls):
		super().tearDownClass()
		frappe.db.rollback()
		frappe.delete_doc("Mode of Payment", TEST_GATEWAY, ignore_missing=True, force=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	@classmethod
	def ensure_test_gateway_mode(cls):
		if not frappe.db.exists("Mode of Payment", TEST_GATEWAY):
			frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": TEST_GATEWAY, "enabled": 1, "type": "Bank"}
			).insert(ignore_permissions=True)
		cash_account = get_company_account(cls.company, "default_cash_account")
		mode = frappe.get_doc("Mode of Payment", TEST_GATEWAY)
		if not any(row.company == cls.company for row in mode.accounts):
			mode.append("accounts", {"company": cls.company, "default_account": cash_account})
			mode.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		frappe.set_user("Administrator")
		StubStripeClient.reset()
		self.enable_gift_cards()
		self.admin_user = make_staff_user(COMMERA_ADMIN)
		self.shopper = self.create_shopper()
		self.item = self.create_item(sale_rate=100.0)
		self.list_item(self.item)
		frappe.db.set_single_value("Commera Settings", "shipping_rule", None)
		frappe.db.set_single_value("Commera Settings", "cod_enabled", 1)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def enable_gift_cards(self, **overrides):
		accounts = ensure_gift_card_accounting(self.company)
		settings = frappe.get_doc("Commera Gift Card Settings")
		settings.enabled = 1
		settings.liability_account = accounts["liability_account"]
		settings.promotional_expense_account = accounts["promotional_expense_account"]
		settings.breakage_income_account = accounts["breakage_income_account"]
		settings.tax_exempt_item_tax_template = accounts["tax_exempt_item_tax_template"]
		settings.max_cards_per_order = 5
		settings.allow_gift_card_purchase_with_gift_card = 0
		settings.post_gl_on_manual_issue = 1
		for field, value in overrides.items():
			settings.set(field, value)
		settings.save(ignore_permissions=True)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")
		return accounts

	def issue_card(self, value: float, *, currency: str | None = None, **kwargs) -> tuple[str, str]:
		previous_user = frappe.session.user
		frappe.set_user("Administrator")
		try:
			result = issue_gift_card(
				initial_value=value,
				currency=currency or self.currency,
				company=self.company,
				**kwargs,
			)
			return result["gift_card"]["name"], result["code"]
		finally:
			frappe.set_user(previous_user)

	def make_order_discount(self, amount: float) -> str:
		previous_user = frappe.session.user
		frappe.set_user("Administrator")
		try:
			discount = frappe.get_doc(
				{
					"doctype": "Commera Discount",
					"title": f"ZZ GC Disc {frappe.generate_hash(length=6)}",
					"discount_type": "Amount Off Order",
					"applies_to": "All Products",
					"value_type": "Fixed Amount",
					"value": amount,
					"currency": self.currency,
				}
			).insert(ignore_permissions=True)
			return add_code(discount.name, f"zzdisc{frappe.generate_hash(length=6)}")
		finally:
			frappe.set_user(previous_user)

	def enable_stripe_gateway(self):
		previous_user = frappe.session.user
		frappe.set_user("Administrator")
		try:
			make_gateway(TEST_GATEWAY, "Stripe Gateway Settings")
			self.addCleanup(frappe.clear_document_cache, "Stripe Gateway Settings", "Stripe Gateway Settings")
			frappe.db.set_single_value("Stripe Gateway Settings", "success_url", "https://example.com/paid")
			frappe.clear_document_cache("Stripe Gateway Settings", "Stripe Gateway Settings")
		finally:
			frappe.set_user(previous_user)

	def place_split_order(
		self,
		*,
		shopper: str | None = None,
		item_code: str | None = None,
		qty: int = 1,
		gift_card_codes: list[str] = (),
		tax_rate: float = 0.0,
	):
		self.enable_stripe_gateway()
		shopper = shopper or self.create_shopper()
		frappe.set_user(shopper)
		cart_sdk.add_lines([{"item_code": item_code or self.item, "qty": qty}])
		for code in gift_card_codes:
			add_gift_card_to_session_cart(code)
		checkout_sdk.set_addresses(BILLING_ADDRESS)
		quotation = get_cart_quotation()
		if tax_rate > 0:
			quotation = add_exclusive_tax_to_quotation(quotation, rate=tax_rate)
		state = checkout_sdk.get()
		due = flt(state["summary"]["amount_due"], 2)

		if due == 0:
			session = checkout_sdk.start_payment("", expected_total=0.0, expected_version=state["version"])
			order_name = checkout_sdk.complete(session["reference_id"])["order"]["name"]
			frappe.set_user("Administrator")
			return frappe.get_doc("Sales Order", order_name), None

		stub_stripe = StubStripeClient()
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			checkout_sdk.start_payment(TEST_GATEWAY, expected_total=due, expected_version=state["version"])

		frappe.set_user("Administrator")
		pr_name = frappe.db.get_value(
			"Gateway Payment Request",
			{"ref_doctype": "Quotation", "ref_docname": quotation.name, "status": "Pending"},
			"name",
		)
		pr = frappe.get_doc("Gateway Payment Request", pr_name)
		StubStripeClient.pay(pr.order_ref)
		with patch(
			"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
			return_value=stub_stripe,
		):
			pr.status = "Paid"
			pr.save(ignore_permissions=True)
		pr.reload()
		return frappe.get_doc("Sales Order", pr.ref_docname), pr


class TestGiftCardCartAndAllocation(GiftCardCheckoutBase):
	def test_unified_apply_code_stores_only_card_ids_and_allocates_post_discount_total(self):
		discount_code = self.make_order_discount(20.0)
		card_one, code_one = self.issue_card(50.0)
		card_two, code_two = self.issue_card(100.0)

		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 2}])  # subtotal 200

		# Unified apply_code handles both discount codes and gift cards cleanly.
		discount_result = cart_sdk.apply_code(discount_code)
		self.assertEqual(discount_result["applied_kind"], "discount")
		self.assertEqual(flt(discount_result["total"]), 180.0)

		gc_result = cart_sdk.apply_code(code_one)
		self.assertEqual(gc_result["applied_kind"], "gift_card")
		self.assertEqual(flt(gc_result["gift_card_total"]), 50.0)
		self.assertEqual(flt(gc_result["amount_due"]), 130.0)

		second_priced = add_gift_card_to_session_cart(code_two)
		self.assertEqual(flt(second_priced["gift_card_total"]), 150.0)
		self.assertEqual(flt(second_priced["amount_due"]), 30.0)
		self.assertEqual(len(second_priced["applied_gift_cards"]), 2)

		# Security invariant: plaintext codes must NEVER appear on Commera Cart or Quotation.
		cart = get_session_cart(for_update=False)
		self.assertEqual(cart.gift_cards, f"{card_one}\n{card_two}")
		self.assertNotIn(code_one, cart.gift_cards)
		self.assertNotIn(code_two, cart.gift_cards)

		state = checkout_sdk.set_addresses(BILLING_ADDRESS)
		quotation = get_cart_quotation()
		self.assertEqual(flt(quotation.commera_gift_card_amount), 150.0)
		self.assertNotIn(code_one, quotation.commera_gift_card_allocations or "")
		self.assertNotIn(code_two, quotation.commera_gift_card_allocations or "")
		self.assertEqual(flt(state["summary"]["total"]), 180.0)
		self.assertEqual(flt(state["summary"]["gift_card_total"]), 150.0)
		self.assertEqual(flt(state["summary"]["amount_due"]), 30.0)

		# COD is suppressed whenever a gift card is applied.
		self.enable_stripe_gateway()
		methods = [row["id"] for row in checkout_sdk.list_payment_methods()]
		self.assertNotIn(COD_PAYMENT_MODE, methods)
		self.assertIn(TEST_GATEWAY, methods)

		# Removing a card updates both cart and open checkout quotation.
		after_remove = cart_sdk.remove_gift_card(card_one)
		self.assertEqual(flt(after_remove["gift_card_total"]), 100.0)
		self.assertEqual(flt(after_remove["amount_due"]), 80.0)
		quotation.reload()
		self.assertEqual(flt(quotation.commera_gift_card_amount), 100.0)

	def test_policies_anti_enumeration_currency_max_cards_and_gc_buys_gc(self):
		from commera.gift_cards.redemption import (
			INVALID_GIFT_CARD_MESSAGE,
			GiftCardRedemptionError,
		)

		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])

		# Anti-enumeration: nonexistent, disabled, frozen, expired, and zero-balance return identical refusal.
		disabled_name, disabled_code = self.issue_card(50.0)
		frozen_name, frozen_code = self.issue_card(50.0)
		expired_name, expired_code = self.issue_card(50.0)
		zero_name, zero_code = self.issue_card(50.0)

		frappe.set_user("Administrator")
		disable_gift_card(disabled_name, reason="Test disabled")
		freeze_gift_card(frozen_name, reason="Test frozen")
		frappe.db.set_value("Commera Gift Card", expired_name, "expires_on", add_days(today(), -1))
		frappe.db.set_value("Commera Gift Card", zero_name, {"balance": 0.0, "status": "Exhausted"})
		frappe.set_user(self.shopper)

		for bad_code in ("ZZZZ-ZZZZ-ZZZZ-ZZZZ", disabled_code, frozen_code, expired_code, zero_code):
			with self.subTest(bad_code=bad_code):
				with self.assertRaises(GiftCardRedemptionError) as ctx:
					add_gift_card_to_session_cart(bad_code)
				self.assertEqual(str(ctx.exception), INVALID_GIFT_CARD_MESSAGE)

		# Same-currency enforcement.
		other_currency = "EUR" if self.currency != "EUR" else "USD"
		_fx_name, fx_code = self.issue_card(50.0, currency=other_currency)
		with self.assertRaises(GiftCardRedemptionError):
			add_gift_card_to_session_cart(fx_code)

		# Max cards per order enforcement.
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Commera Gift Card Settings", "max_cards_per_order", 2)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")
		frappe.set_user(self.shopper)

		_c1, code1 = self.issue_card(10.0)
		_c2, code2 = self.issue_card(10.0)
		_c3, code3 = self.issue_card(10.0)
		add_gift_card_to_session_cart(code1)
		add_gift_card_to_session_cart(code2)
		with self.assertRaises(GiftCardRedemptionError):
			add_gift_card_to_session_cart(code3)

		# Gift card purchase with gift card rejected unless explicitly enabled.
		frappe.set_user(self.admin_user)
		gc_product = create_gift_card_product(
			title=f"ZZ Buy GC {frappe.generate_hash(length=6)}",
			denominations=[50],
			publish=1,
		)
		gc_item_code = gc_product["variants"][0]["item_code"]

		shopper_two = self.create_shopper()
		frappe.set_user(shopper_two)
		cart_sdk.add_lines([{"item_code": gc_item_code, "qty": 1}])
		with self.assertRaisesRegex(GiftCardRedemptionError, "purchase gift cards"):
			add_gift_card_to_session_cart(code3)

		frappe.set_user("Administrator")
		frappe.db.set_single_value("Commera Gift Card Settings", "allow_gift_card_purchase_with_gift_card", 1)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")
		frappe.set_user(shopper_two)
		priced = add_gift_card_to_session_cart(code3)
		self.assertEqual(flt(priced["gift_card_total"]), 10.0)

	def test_checkout_version_changes_on_balance_drift_and_drops_ineligible_cards(self):
		card_name, card_code = self.issue_card(60.0)
		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		add_gift_card_to_session_cart(card_code)
		state = checkout_sdk.set_addresses(BILLING_ADDRESS)
		initial_version = state["version"]

		# Balance drifts down externally -> checkout version changes and start_payment refuses stale version.
		frappe.set_user("Administrator")
		frappe.db.set_value("Commera Gift Card", card_name, "balance", 25.0)
		self.enable_stripe_gateway()
		frappe.set_user(self.shopper)

		# The refusal keeps the refreshed amount with a real commit, which would keep this test's records.
		with patch.object(frappe.db, "commit"), self.assertRaises(CheckoutPriceChangedError):
			checkout_sdk.start_payment(TEST_GATEWAY, expected_total=40.0, expected_version=initial_version)

		quotation = get_cart_quotation()
		self.assertNotEqual(get_checkout_version(quotation), initial_version)
		self.assertEqual(flt(quotation.commera_gift_card_amount), 25.0)

		# Freeze the card -> repricing surfaces dropped_gift_cards notice.
		frappe.set_user("Administrator")
		freeze_gift_card(card_name, reason="Investigating")
		frappe.set_user(self.shopper)

		priced = cart_sdk.get_priced_cart()
		self.assertEqual(priced["applied_gift_cards"], [])
		self.assertEqual(len(priced["dropped_gift_cards"]), 1)
		self.assertEqual(priced["dropped_gift_cards"][0]["gift_card"], card_name)
		self.assertTrue(priced["dropped_gift_cards"][0]["removed"])

		# Clearing an ordered cart clears gift_cards as well.
		cart = get_session_cart(for_update=False)
		self.assertTrue(cart.gift_cards)
		clear_ordered_cart(quotation, self.shopper)
		cart.reload()
		self.assertFalse(cart.gift_cards)


def get_test_tax_account(company: str, label: str = "ZZ GC VAT") -> str:
	abbr = frappe.get_cached_value("Company", company, "abbr")
	name = f"{label} - {abbr}"
	if not frappe.db.exists("Account", name):
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": label,
				"company": company,
				"parent_account": f"Current Liabilities - {abbr}",
				"account_type": "Tax",
			}
		).insert(ignore_permissions=True)
	return name


def add_exclusive_tax_to_quotation(quotation, rate: float = 18.0):
	from commera.checkout.session import save_cart_quotation

	quotation.append(
		"taxes",
		{
			"charge_type": "On Net Total",
			"account_head": get_test_tax_account(quotation.company),
			"description": "ZZ GC VAT",
			"rate": rate,
		},
	)
	save_cart_quotation(quotation)
	return quotation.reload()


class TestGiftCardCheckoutAndHolds(GiftCardCheckoutBase):
	def test_full_gift_card_checkout_posts_full_taxed_invoice_and_gift_card_payment_entries(self):
		from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE

		accounts = self.enable_gift_cards()
		card_one, code_one = self.issue_card(50.0)
		card_two, code_two = self.issue_card(100.0)

		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])  # 100
		add_gift_card_to_session_cart(code_one)
		add_gift_card_to_session_cart(code_two)
		checkout_sdk.set_addresses(BILLING_ADDRESS)

		quotation = add_exclusive_tax_to_quotation(get_cart_quotation(), rate=18.0)
		self.assertEqual(flt(get_charge_amount(quotation), 2), 118.0)
		self.assertEqual(flt(quotation.commera_gift_card_amount, 2), 118.0)
		self.assertEqual(checkout_sdk.list_payment_methods(), [])

		state = checkout_sdk.get()
		self.assertEqual(flt(state["summary"]["amount_due"], 2), 0.0)

		session = checkout_sdk.start_payment("", expected_total=0.0, expected_version=state["version"])
		self.assertIn("/account/orders/confirmation", session["redirect_url"])
		self.assertEqual(frappe.db.count("Gateway Payment Request", {"ref_docname": quotation.name}), 0)

		result = checkout_sdk.complete(session["reference_id"])
		self.assertEqual(result["status"], "Paid")
		order_name = result["order"]["name"]

		# Idempotent second confirmation returns the same order.
		replay = checkout_sdk.complete(session["reference_id"])
		self.assertEqual(replay["order"]["name"], order_name)

		frappe.set_user("Administrator")
		sales_order = frappe.get_doc("Sales Order", order_name)
		self.assertEqual(sales_order.docstatus, 1)
		self.assertEqual(sales_order.custom_ecommerce_payment_mode, GIFT_CARD_PAYMENT_MODE)
		self.assertEqual(flt(sales_order.grand_total, 2), 118.0)
		self.assertEqual(flt(sales_order.commera_gift_card_amount, 2), 118.0)
		self.assertNotIn(code_one, sales_order.commera_gift_card_allocations or "")
		self.assertNotIn(code_two, sales_order.commera_gift_card_allocations or "")

		invoices = list(
			set(
				frappe.get_all(
					"Sales Invoice Item", {"sales_order": sales_order.name, "docstatus": 1}, pluck="parent"
				)
			)
		)
		self.assertEqual(len(invoices), 1)
		invoice = frappe.get_doc("Sales Invoice", invoices[0])
		self.assertEqual(flt(invoice.grand_total, 2), 118.0)
		self.assertEqual(flt(invoice.total_taxes_and_charges, 2), 18.0)
		self.assertEqual(flt(invoice.outstanding_amount, 2), 0.0)
		self.assertEqual(invoice.status, "Paid")

		# Two Receive Payment Entries on Gift Card Liability, linked to Redeem transactions.
		tx_rows = frappe.get_all(
			"Commera Gift Card Transaction",
			filters={
				"reference_doctype": "Sales Order",
				"reference_name": sales_order.name,
				"transaction_type": "Redeem",
			},
			fields=["name", "gift_card", "amount", "payment_entry", "idempotency_key"],
			order_by="gift_card asc",
		)
		self.assertEqual(len(tx_rows), 2)
		by_card = {row.gift_card: row for row in tx_rows}
		self.assertEqual(flt(by_card[card_one].amount, 2), -50.0)
		self.assertEqual(flt(by_card[card_two].amount, 2), -68.0)
		self.assertEqual(by_card[card_one].idempotency_key, f"redeem:{sales_order.name}:{card_one}")
		self.assertEqual(by_card[card_two].idempotency_key, f"redeem:{sales_order.name}:{card_two}")

		for row in tx_rows:
			pe = frappe.get_doc("Payment Entry", row.payment_entry)
			self.assertEqual(pe.payment_type, "Receive")
			self.assertEqual(pe.mode_of_payment, GIFT_CARD_PAYMENT_MODE)
			self.assertEqual(pe.paid_to, accounts["liability_account"])
			self.assertEqual(pe.reference_no, row.name)

		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", card_one, ["balance", "reserved_amount", "status"]),
			(0.0, 0.0, "Exhausted"),
		)
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", card_two, ["balance", "reserved_amount", "status"]),
			(32.0, 0.0, "Active"),
		)
		self.assertEqual(
			frappe.db.count("Commera Event", {"event": "order_paid", "reference_name": sales_order.name}), 1
		)

	def test_split_tender_hold_capture_release_expiry_and_late_payment_safety(self):
		from commera.checkout.payment_request import (
			on_payment_request_update,
			validate_charged_amount_matches_cart,
		)
		from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
		from commera.gift_cards.redemption import expire_overdue_holds as expire_gift_card_holds

		self.enable_stripe_gateway()
		card_name, card_code = self.issue_card(50.0)

		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		add_gift_card_to_session_cart(card_code)
		checkout_sdk.set_addresses(BILLING_ADDRESS)
		quotation = add_exclusive_tax_to_quotation(
			get_cart_quotation(), rate=18.0
		)  # total 118, gc 50, due 68
		state = checkout_sdk.get()
		self.assertEqual(flt(state["summary"]["amount_due"], 2), 68.0)

		# Patch commit so this single-connection test stays inside IntegrationTestCase rollback.
		stub_stripe = StubStripeClient()
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			checkout_sdk.start_payment(TEST_GATEWAY, expected_total=68.0, expected_version=state["version"])

		frappe.set_user("Administrator")
		pr_name = frappe.db.get_value(
			"Gateway Payment Request", {"ref_doctype": "Quotation", "ref_docname": quotation.name}, "name"
		)
		self.assertTrue(pr_name)
		pr = frappe.get_doc("Gateway Payment Request", pr_name)
		self.assertEqual(flt(pr.amount, 2), 68.0)

		# Minor-unit validation accepts remaining due (68) and rejects mismatched amount (67).
		validate_charged_amount_matches_cart(quotation, pr)
		bad_pr = frappe._dict(currency_code=pr.currency_code, amount=67.0)
		with self.assertRaises(frappe.ValidationError):
			validate_charged_amount_matches_cart(quotation, bad_pr)

		# Hold is Active and reserved_amount == 50.
		holds = frappe.get_all(
			"Commera Gift Card Hold",
			filters={"gateway_payment_request": pr.name},
			fields=["name", "status", "amount", "gift_card"],
		)
		self.assertEqual(len(holds), 1)
		self.assertEqual((holds[0].status, flt(holds[0].amount, 2)), ("Active", 50.0))
		self.assertEqual(frappe.db.get_value("Commera Gift Card", card_name, "reserved_amount"), 50.0)

		# Gateway failure releases the hold cleanly.
		pr.status = "Not Paid"
		pr.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Commera Gift Card Hold", holds[0].name, "status"), "Released")
		self.assertEqual(frappe.db.get_value("Commera Gift Card", card_name, "reserved_amount"), 0.0)

		# Start a second split-tender session, verify 5-min expiry sweeper expires overdue hold.
		frappe.set_user(self.shopper)
		state = checkout_sdk.get()
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			checkout_sdk.start_payment(TEST_GATEWAY, expected_total=68.0, expected_version=state["version"])

		frappe.set_user("Administrator")
		pr2_name = frappe.db.get_value(
			"Gateway Payment Request",
			{"ref_doctype": "Quotation", "ref_docname": quotation.name, "status": "Pending"},
			"name",
		)
		hold2_name = frappe.db.get_value(
			"Commera Gift Card Hold", {"gateway_payment_request": pr2_name}, "name"
		)
		frappe.db.set_value(
			"Commera Gift Card Hold", hold2_name, "expires_at", add_to_date(now_datetime(), minutes=-5)
		)
		expired_holds = expire_gift_card_holds()
		self.assertIn(hold2_name, expired_holds)
		self.assertEqual(frappe.db.get_value("Commera Gift Card Hold", hold2_name, "status"), "Expired")
		self.assertEqual(frappe.db.get_value("Commera Gift Card", card_name, "reserved_amount"), 0.0)

		# Late payment Case A: hold expired, balance STILL available -> re-debits atomically & places order!
		pr2 = frappe.get_doc("Gateway Payment Request", pr2_name)
		pr2.status = "Paid"
		pr2.save(ignore_permissions=True)
		pr2.reload()
		self.assertEqual(pr2.ref_doctype, "Sales Order")
		sales_order = frappe.get_doc("Sales Order", pr2.ref_docname)
		self.assertEqual(sales_order.docstatus, 1)
		self.assertEqual(flt(sales_order.grand_total, 2), 118.0)
		self.assertEqual(flt(sales_order.commera_gift_card_amount, 2), 50.0)
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", card_name, ["balance", "reserved_amount", "status"]),
			(0.0, 0.0, "Exhausted"),
		)

		# Invoice has BOTH Gift Card PE ($50) and Gateway PE ($68) -> fully Paid!
		invoice_name = frappe.db.get_value(
			"Sales Invoice Item", {"sales_order": sales_order.name, "docstatus": 1}, "parent"
		)
		invoice = frappe.get_doc("Sales Invoice", invoice_name)
		self.assertEqual(flt(invoice.outstanding_amount, 2), 0.0)
		pe_refs = frappe.get_all(
			"Payment Entry Reference",
			filters={"reference_doctype": "Sales Invoice", "reference_name": invoice.name, "docstatus": 1},
			pluck="parent",
		)
		pes = frappe.get_all(
			"Payment Entry",
			filters={"name": ("in", pe_refs), "docstatus": 1},
			fields=["mode_of_payment", "paid_amount"],
		)
		by_mode = {row.mode_of_payment: flt(row.paid_amount, 2) for row in pes}
		self.assertEqual(by_mode, {GIFT_CARD_PAYMENT_MODE: 50.0, TEST_GATEWAY: 68.0})

		# Late payment Case B: hold expired AND balance spent elsewhere -> NO negative balance, flagged for review!
		card_b, code_b = self.issue_card(50.0)
		shopper_b = self.create_shopper()
		frappe.set_user(shopper_b)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		add_gift_card_to_session_cart(code_b)
		state_b = checkout_sdk.set_addresses(BILLING_ADDRESS)
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			checkout_sdk.start_payment(TEST_GATEWAY, expected_total=50.0, expected_version=state_b["version"])

		frappe.set_user("Administrator")
		pr_b_name = frappe.db.get_value(
			"Gateway Payment Request",
			{"ref_doctype": "Quotation", "ref_docname": state_b["cart"], "status": "Pending"},
			"name",
		)
		hold_b = frappe.db.get_value("Commera Gift Card Hold", {"gateway_payment_request": pr_b_name}, "name")
		frappe.db.set_value(
			"Commera Gift Card Hold", hold_b, "expires_at", add_to_date(now_datetime(), minutes=-5)
		)
		expire_gift_card_holds()
		# Spend the card elsewhere while hold was expired!
		frappe.db.set_value("Commera Gift Card", card_b, {"balance": 10.0})

		pr_b = frappe.get_doc("Gateway Payment Request", pr_b_name)
		pr_b.status = "Paid"
		pr_b.save(ignore_permissions=True)
		pr_b.reload()

		# Order NOT placed, balance NEVER negative, flagged via late_payments!
		self.assertEqual(frappe.db.get_value("Quotation", state_b["cart"], "docstatus"), 0)
		self.assertEqual(flt(frappe.db.get_value("Commera Gift Card", card_b, "balance"), 2), 10.0)
		self.assertEqual(flt(frappe.db.get_value("Commera Gift Card", card_b, "reserved_amount"), 2), 0.0)
		self.assertEqual(pr_b.status_reason_code, "gift_card_shortfall")
		self.assertTrue(
			frappe.db.exists(
				"Notification Log",
				{"document_type": "Quotation", "document_name": state_b["cart"], "type": "Alert"},
			)
		)


class TestGiftCardCheckoutConcurrency(GiftCardCheckoutBase):
	"""Real multi-connection concurrency tests committing fixtures explicitly and cleaning them up."""

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		enqueue_patch = patch.object(frappe, "enqueue")
		enqueue_patch.start()
		self.addCleanup(enqueue_patch.stop)
		frappe.flags.mute_emails = True
		frappe.set_user("Administrator")
		StubStripeClient.reset()
		self._prev_gc_enabled = cint(frappe.db.get_single_value("Commera Gift Card Settings", "enabled"))
		self._prev_shipping_rule = frappe.db.get_single_value("Commera Settings", "shipping_rule")
		self._prev_cod_enabled = cint(frappe.db.get_single_value("Commera Settings", "cod_enabled"))
		self.enable_gift_cards()
		self.item = self.create_item(sale_rate=100.0, stock_qty=0, is_stock_item=0)
		self.list_item(self.item)
		frappe.db.set_single_value("Commera Settings", "shipping_rule", None)
		frappe.db.set_single_value("Commera Settings", "cod_enabled", 1)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def cleanup_committed_run(
		self,
		*,
		quotations: list[tuple[str, str, str]],
		card_name: str,
		shoppers: list[str],
		remove_gateway: bool = False,
	):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.flags.mute_emails = True
		order_names: set[str] = set()
		voucher_names: set[str] = set()
		for _shopper, q_name, _ver in quotations:
			for pr_name in frappe.get_all("Gateway Payment Request", {"ref_docname": q_name}, pluck="name"):
				frappe.delete_doc("Gateway Payment Request", pr_name, force=True, ignore_permissions=True)
			orders = set(frappe.get_all("Sales Order Item", {"prevdoc_docname": q_name}, pluck="parent"))
			order_names.update(orders)
			for order_name in orders:
				for pr_name in frappe.get_all(
					"Gateway Payment Request", {"ref_docname": order_name}, pluck="name"
				):
					frappe.delete_doc("Gateway Payment Request", pr_name, force=True, ignore_permissions=True)
				invoices = set(
					frappe.get_all("Sales Invoice Item", {"sales_order": order_name}, pluck="parent")
				)
				for pe_name in set(
					frappe.get_all(
						"Payment Entry Reference",
						{"reference_name": ("in", list(invoices) or [""])},
						pluck="parent",
					)
				):
					voucher_names.add(pe_name)
					pe = frappe.get_doc("Payment Entry", pe_name)
					if pe.docstatus == 1:
						pe.cancel()
					frappe.delete_doc("Payment Entry", pe_name, force=True, ignore_permissions=True)
				for inv_name in invoices:
					voucher_names.add(inv_name)
					inv = frappe.get_doc("Sales Invoice", inv_name)
					if inv.docstatus == 1:
						inv.cancel()
					frappe.delete_doc("Sales Invoice", inv_name, force=True, ignore_permissions=True)
				so = frappe.get_doc("Sales Order", order_name)
				if so.docstatus == 1:
					so.cancel()
				frappe.delete_doc("Sales Order", order_name, force=True, ignore_permissions=True)
			if frappe.db.exists("Quotation", q_name):
				q = frappe.get_doc("Quotation", q_name)
				if q.docstatus == 1:
					q.cancel()
				frappe.delete_doc("Quotation", q_name, force=True, ignore_permissions=True)

		frappe.db.delete("Commera Gift Card Hold", {"gift_card": card_name})
		frappe.db.delete("Commera Gift Card Transaction", {"gift_card": card_name})
		issue_je = frappe.db.get_value("Commera Gift Card", card_name, "issue_journal_entry")
		if issue_je and frappe.db.exists("Journal Entry", issue_je):
			voucher_names.add(issue_je)
			je = frappe.get_doc("Journal Entry", issue_je)
			if je.docstatus == 1:
				je.cancel()
			frappe.delete_doc("Journal Entry", issue_je, force=True, ignore_permissions=True)
		frappe.delete_doc("Commera Gift Card", card_name, ignore_missing=True, force=True)

		if voucher_names:
			frappe.db.delete("GL Entry", {"voucher_no": ("in", list(voucher_names))})
			frappe.db.delete("Payment Ledger Entry", {"voucher_no": ("in", list(voucher_names))})

		ref_names = list(order_names | {q_name for _, q_name, _ in quotations} | {card_name})
		if ref_names:
			event_names = frappe.get_all("Commera Event", {"reference_name": ("in", ref_names)}, pluck="name")
			if event_names:
				frappe.db.delete("Commera Event Delivery", {"parent": ("in", event_names)})
				frappe.db.delete("Commera Event", {"name": ("in", event_names)})
			queue_names = frappe.get_all("Email Queue", {"reference_name": ("in", ref_names)}, pluck="name")
			if queue_names:
				frappe.db.delete("Email Queue Recipient", {"parent": ("in", queue_names)})
				frappe.db.delete("Email Queue", {"name": ("in", queue_names)})
			frappe.db.delete("Notification Log", {"document_name": ("in", ref_names)})

		quotation_names = [q_name for _, q_name, _ in quotations]
		for checkout_name in frappe.get_all(
			"Commera Abandoned Checkout",
			or_filters={"quotation": ("in", quotation_names or [""]), "user": ("in", shoppers or [""])},
			pluck="name",
		):
			frappe.delete_doc(
				"Commera Abandoned Checkout", checkout_name, force=True, ignore_permissions=True
			)

		for shopper in shoppers:
			cart_names = frappe.get_all("Commera Cart", {"user": shopper}, pluck="name")
			frappe.db.delete("Commera Cart Line", {"parent": ("in", cart_names or [""])})
			frappe.db.delete("Commera Cart", {"user": shopper})
			frappe.db.delete("Storefront Analytics Event", {"visitor_user": shopper})
			contact_names = frappe.get_all("Contact", {"user": shopper}, pluck="name")
			customer_names = list(
				set(
					frappe.get_all(
						"Dynamic Link",
						{
							"parenttype": "Contact",
							"parent": ("in", contact_names or [""]),
							"link_doctype": "Customer",
						},
						pluck="link_name",
					)
				)
			)
			address_names = list(
				set(
					frappe.get_all(
						"Dynamic Link",
						{
							"parenttype": "Address",
							"link_doctype": "Customer",
							"link_name": ("in", customer_names or [""]),
						},
						pluck="parent",
					)
				)
			)
			for address_name in address_names:
				frappe.delete_doc("Address", address_name, ignore_missing=True, force=True)
			for contact_name in contact_names:
				frappe.delete_doc("Contact", contact_name, ignore_missing=True, force=True)
			for customer_name in customer_names:
				frappe.delete_doc("Customer", customer_name, ignore_missing=True, force=True)
			frappe.delete_doc("User", shopper, ignore_missing=True, force=True)

		variant_parents = frappe.get_all("Color Size Item", {"item_code": self.item}, pluck="parent")
		frappe.db.delete("Color Size Item", {"item_code": self.item})
		if variant_parents:
			frappe.db.delete("Style Attribute Variant", {"name": ("in", variant_parents)})
		frappe.db.delete("Style Attribute Variant", {"item_style": self.item})
		frappe.db.delete("Item Price", {"item_code": self.item})
		frappe.delete_doc("Item", self.item, ignore_missing=True, force=True)

		if remove_gateway:
			frappe.delete_doc("Payment Gateway Profile", TEST_GATEWAY, ignore_missing=True, force=True)

		frappe.db.set_single_value("Commera Gift Card Settings", "enabled", self._prev_gc_enabled)
		frappe.db.set_single_value("Commera Settings", "shipping_rule", self._prev_shipping_rule)
		frappe.db.set_single_value("Commera Settings", "cod_enabled", self._prev_cod_enabled)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	def run_parallel_threads(self, targets: list):
		site, sites_path = frappe.local.site, frappe.local.sites_path
		barrier = threading.Barrier(len(targets))
		results = [None] * len(targets)
		errors = [None] * len(targets)

		def runner(index, fn):
			frappe.init(site, sites_path=sites_path)
			frappe.connect()
			frappe.flags.mute_emails = True
			try:
				barrier.wait(timeout=15)
				results[index] = fn()
				frappe.db.commit()  # nosemgrep: frappe-manual-commit
			except Exception as error:
				frappe.db.rollback()
				errors[index] = error
			finally:
				frappe.destroy()

		threads = [threading.Thread(target=runner, args=(i, fn)) for i, fn in enumerate(targets)]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join(timeout=30)
		return results, errors

	def test_parallel_open_checkout_cannot_double_spend_or_over_reserve_gift_card(self):
		card_name, card_code = self.issue_card(100.0)
		shopper_a = self.create_shopper()
		shopper_b = self.create_shopper()

		quotations = []
		for shopper in (shopper_a, shopper_b):
			frappe.set_user(shopper)
			cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
			add_gift_card_to_session_cart(card_code)
			state = checkout_sdk.set_addresses(BILLING_ADDRESS)
			quotations.append((shopper, state["cart"], state["version"]))

		frappe.set_user("Administrator")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.addCleanup(
			self.cleanup_committed_run,
			quotations=quotations,
			card_name=card_name,
			shoppers=[shopper_a, shopper_b],
		)

		def place_for(shopper, version):
			frappe.set_user(shopper)
			return checkout_sdk.start_payment("", expected_total=0.0, expected_version=version)

		results, errors = self.run_parallel_threads(
			[
				lambda: place_for(quotations[0][0], quotations[0][2]),
				lambda: place_for(quotations[1][0], quotations[1][2]),
			]
		)
		succeeded = [r for r in results if r is not None]
		failed = [e for e in errors if e is not None]
		self.assertEqual(
			len(succeeded), 1, f"Expected exactly 1 winner, got results={results}, errors={errors}"
		)
		self.assertEqual(len(failed), 1)

		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		balance, reserved, status = frappe.db.get_value(
			"Commera Gift Card", card_name, ["balance", "reserved_amount", "status"]
		)
		self.assertEqual((flt(balance, 2), flt(reserved, 2), status), (0.0, 0.0, "Exhausted"))
		self.assertEqual(
			frappe.db.count(
				"Commera Gift Card Transaction", {"gift_card": card_name, "transaction_type": "Redeem"}
			),
			1,
		)

	def test_parallel_split_tender_open_checkout_and_webhook_poll_never_overdraw_or_leak_holds(self):
		from commera.checkout.payment_request import on_payment_request_update
		from commera.checkout.payments import resolve_checkout_payment

		self.enable_stripe_gateway()
		card_name, card_code = self.issue_card(50.0)
		shopper_a = self.create_shopper()
		shopper_b = self.create_shopper()

		quotations = []
		for shopper in (shopper_a, shopper_b):
			frappe.set_user(shopper)
			cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])  # 100 total, 50 gc, 50 due
			add_gift_card_to_session_cart(card_code)
			state = checkout_sdk.set_addresses(BILLING_ADDRESS)
			quotations.append((shopper, state["cart"], state["version"]))

		frappe.set_user("Administrator")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.addCleanup(
			self.cleanup_committed_run,
			quotations=quotations,
			card_name=card_name,
			shoppers=[shopper_a, shopper_b],
			remove_gateway=True,
		)

		def start_split(shopper, version):
			stub_stripe = StubStripeClient()
			frappe.set_user(shopper)
			with patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			):
				return checkout_sdk.start_payment(TEST_GATEWAY, expected_total=50.0, expected_version=version)

		results, errors = self.run_parallel_threads(
			[
				lambda: start_split(quotations[0][0], quotations[0][2]),
				lambda: start_split(quotations[1][0], quotations[1][2]),
			]
		)
		winners = [i for i, r in enumerate(results) if r is not None]
		losers = [i for i, e in enumerate(errors) if e is not None]
		self.assertEqual(len(winners), 1, f"Expected 1 hold winner, got results={results}, errors={errors}")
		self.assertEqual(len(losers), 1)

		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		self.assertEqual(flt(frappe.db.get_value("Commera Gift Card", card_name, "reserved_amount"), 2), 50.0)
		self.assertEqual(
			frappe.db.count("Commera Gift Card Hold", {"gift_card": card_name, "status": "Active"}), 1
		)

		# Now race webhook capture + shopper confirm_payment poll on the winning payment request!
		winner_idx = winners[0]
		winner_shopper, winner_q, _ver = quotations[winner_idx]
		pr_name = frappe.db.get_value(
			"Gateway Payment Request", {"ref_doctype": "Quotation", "ref_docname": winner_q}, "name"
		)
		frappe.db.set_value("Gateway Payment Request", pr_name, "status", "Paid")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

		def webhook_capture():
			frappe.set_user("Administrator")
			on_payment_request_update(frappe.get_doc("Gateway Payment Request", pr_name))

		def poll_capture():
			frappe.set_user(winner_shopper)
			return resolve_checkout_payment(pr_name)

		self.run_parallel_threads([webhook_capture, poll_capture])
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

		placed_orders = list(
			set(frappe.get_all("Sales Order Item", {"prevdoc_docname": winner_q}, pluck="parent"))
		)
		self.assertEqual(len(placed_orders), 1)
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", card_name, ["balance", "reserved_amount", "status"]),
			(0.0, 0.0, "Exhausted"),
		)
		self.assertEqual(
			frappe.db.count(
				"Commera Gift Card Transaction", {"gift_card": card_name, "transaction_type": "Redeem"}
			),
			1,
		)

	def test_a_database_error_while_creating_the_payment_releases_the_holds(self):
		self.enable_stripe_gateway()
		card_name, card_code = self.issue_card(50.0)
		shopper = self.create_shopper()
		frappe.set_user(shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		add_gift_card_to_session_cart(card_code)
		state = checkout_sdk.set_addresses(BILLING_ADDRESS)
		self.addCleanup(
			self.cleanup_committed_run,
			quotations=[(shopper, state["cart"], state["version"])],
			card_name=card_name,
			shoppers=[shopper],
			remove_gateway=True,
		)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

		# PostgreSQL refuses every later query in a transaction once one query has failed.
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.create_session",
				side_effect=lambda *args, **kwargs: frappe.db.sql("SELECT name FROM `tabZZ Missing Table`"),
			),
			self.assertRaises(frappe.db.ProgrammingError) as failure,
		):
			checkout_sdk.start_payment(TEST_GATEWAY, expected_total=50.0, expected_version=state["version"])
		self.assertTrue(frappe.db.is_table_missing(failure.exception))

		frappe.set_user("Administrator")
		self.assertEqual(flt(frappe.db.get_value("Commera Gift Card", card_name, "reserved_amount"), 2), 0.0)
		self.assertEqual(
			frappe.get_all("Commera Gift Card Hold", {"gift_card": card_name}, pluck="status"), ["Released"]
		)
		self.assertFalse(frappe.db.exists("Gateway Payment Request", {"ref_docname": state["cart"]}))


class TestGiftCardRefundsAndGLReconciliation(GiftCardCheckoutBase):
	def test_split_tender_refund_status_and_shopper_full_cancellation(self):
		from commera.api.admin.refunds import get_sales_order_refund_status
		from commera.orders.refunds import cancel_shopper_order

		card_name, card_code = self.issue_card(40.0)
		shopper = self.create_shopper()
		order, _payment_request = self.place_split_order(
			shopper=shopper, qty=1, gift_card_codes=[card_code]
		)  # 100 total: 40 GC (Exhausted) + 60 Gateway

		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", card_name, ["balance", "status"]),
			(0.0, "Exhausted"),
		)

		status = get_sales_order_refund_status(order.name)
		self.assertTrue(status["can_refund"])
		self.assertEqual(flt(status["gateway_refundable"], 2), 60.0)
		self.assertEqual(flt(status["total_refundable"], 2), 100.0)
		self.assertEqual(flt(status["refundable_amount"], 2), 100.0)
		self.assertEqual(len(status["gift_cards"]), 1)
		self.assertEqual(status["gift_cards"][0]["gift_card"], card_name)
		self.assertEqual(flt(status["gift_cards"][0]["captured"], 2), 40.0)
		self.assertEqual(flt(status["gift_cards"][0]["refunded"], 2), 0.0)
		self.assertEqual(flt(status["gift_cards"][0]["refundable"], 2), 40.0)

		# Shopper full cancellation refunds BOTH gateway (60) and gift card (40 -> Active)!
		stub_stripe = StubStripeClient()
		frappe.set_user(shopper)
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			cancel_shopper_order(order.name)

		frappe.set_user("Administrator")
		order.reload()
		self.assertEqual(order.docstatus, 2)
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", card_name, ["balance", "status"]),
			(40.0, "Active"),
		)
		self.assertEqual(
			frappe.db.count(
				"Commera Gift Card Transaction",
				{"gift_card": card_name, "transaction_type": "Refund", "reference_name": order.name},
			),
			1,
		)
		after_status = get_sales_order_refund_status(order.name)
		self.assertFalse(after_status["can_refund"])
		self.assertEqual(flt(after_status["amount_refunded"], 2), 100.0)

	def test_merchant_partial_split_refund_and_refund_as_new_gift_card(self):
		from commera.api.admin.refunds import create_order_refund, get_sales_order_refund_status
		from commera.emails.notifications import seed_customer_emails
		from commera.gift_cards.accounting import get_gift_card_liability_gl_balance

		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		seed_customer_emails()

		card_name, card_code = self.issue_card(40.0)
		shopper = self.create_shopper()
		order, _pr = self.place_split_order(
			shopper=shopper, qty=1, gift_card_codes=[card_code]
		)  # 100 total: 40 GC + 60 Gateway

		stub_stripe = StubStripeClient()
		review = get_sales_order_refund_status(order.name)
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			part_one = create_order_refund(
				order.name,
				expected_version=review["version"],
				gateway_amount=25.0,
				gift_card_allocations=[{"gift_card": card_name, "amount": 15.0}],
			)

		self.assertEqual(flt(part_one["total_refunded"], 2), 40.0)
		self.assertEqual(flt(frappe.db.get_value("Commera Gift Card", card_name, "balance"), 2), 15.0)
		self.assertEqual(frappe.db.get_value("Commera Gift Card", card_name, "status"), "Active")

		mid_status = get_sales_order_refund_status(order.name)
		self.assertEqual(flt(mid_status["gateway_refundable"], 2), 35.0)
		self.assertEqual(flt(mid_status["gift_cards"][0]["refundable"], 2), 25.0)
		self.assertEqual(flt(mid_status["total_refundable"], 2), 60.0)

		# Refund remaining 30 as a NEW active gift card (source="Refund", emailed + Credit Note + Pay PE)!
		gl_before = get_gift_card_liability_gl_balance(self.company)
		as_gc = create_order_refund(
			order.name,
			amount=30.0,
			expected_version=mid_status["version"],
			refund_as_gift_card=1,
		)
		self.assertTrue(as_gc["issued_gift_card"])
		self.assertEqual(as_gc["issued_gift_card"]["source"], "Refund")
		self.assertEqual(as_gc["issued_gift_card"]["status"], "Active")
		self.assertEqual(flt(as_gc["issued_gift_card"]["balance"], 2), 30.0)
		self.assertTrue(as_gc["credit_note"])
		gl_after = get_gift_card_liability_gl_balance(self.company)
		self.assertEqual(flt(gl_after - gl_before, 2), 30.0)

		# Shopper received the gift card email.
		self.assertTrue(
			frappe.db.exists(
				"Email Queue",
				{
					"reference_doctype": "Commera Gift Card",
					"reference_name": as_gc["issued_gift_card"]["name"],
				},
			)
		)
		end_status = get_sales_order_refund_status(order.name)
		self.assertEqual(flt(end_status["total_refundable"], 2), 30.0)

	def test_purchased_gift_card_refund_guard_auto_disables_unused_and_blocks_spent(self):
		from commera.api.admin.refunds import create_order_refund
		from commera.gift_cards.accounting import get_gift_card_liability_gl_balance
		from commera.gift_cards.ledger import debit as debit_gift_card

		frappe.set_user(self.admin_user)
		gc_product = create_gift_card_product(
			title=f"ZZ Refund Guard GC {frappe.generate_hash(length=6)}",
			denominations=[100],
			publish=1,
		)
		gc_item = gc_product["variants"][0]["item_code"]

		# Case 1: Untouched purchased card -> auto-disabled & GL reversed on merchant refund.
		gl_before = get_gift_card_liability_gl_balance(self.company)
		order_unused, _pr1 = self.place_split_order(item_code=gc_item, qty=1)
		purchased_unused = frappe.db.get_value(
			"Commera Gift Card", {"sales_order": order_unused.name, "source": "Purchased"}, "name"
		)
		self.assertTrue(purchased_unused)
		self.assertEqual(flt(get_gift_card_liability_gl_balance(self.company) - gl_before, 2), 100.0)

		stub_stripe = StubStripeClient()
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			refund_result = create_order_refund(order_unused.name)

		self.assertIn(purchased_unused, refund_result["disabled_purchased_cards"])
		self.assertEqual(
			frappe.db.get_value(
				"Commera Gift Card", purchased_unused, ["status", "balance", "status_reason"]
			),
			("Disabled", 0.0, "Purchase order refunded"),
		)
		self.assertEqual(
			frappe.db.count(
				"Commera Gift Card Transaction",
				{"gift_card": purchased_unused, "transaction_type": "Disable"},
			),
			1,
		)
		self.assertEqual(flt(get_gift_card_liability_gl_balance(self.company) - gl_before, 2), 0.0)

		# Case 2: Partially redeemed purchased card -> blocks automatic refund with exact spent amount!
		order_spent, _pr2 = self.place_split_order(item_code=gc_item, qty=1)
		purchased_spent = frappe.db.get_value(
			"Commera Gift Card", {"sales_order": order_spent.name, "source": "Purchased"}, "name"
		)
		debit_gift_card(purchased_spent, 35.0, transaction_type="Redeem", post_gl=0, note="Spent part")

		with self.assertRaisesRegex(frappe.ValidationError, "35"):
			create_order_refund(order_spent.name)
		self.assertEqual(frappe.db.get_value("Commera Gift Card", purchased_spent, "status"), "Active")

		# Case 3: Purchased card with an active checkout hold -> blocks refund with reserved amount!
		order_held, _pr3 = self.place_split_order(item_code=gc_item, qty=1)
		purchased_held = frappe.db.get_value(
			"Commera Gift Card", {"sales_order": order_held.name, "source": "Purchased"}, "name"
		)
		frappe.db.set_value("Commera Gift Card", purchased_held, "reserved_amount", 25.0)
		with self.assertRaisesRegex(frappe.ValidationError, "25"):
			create_order_refund(order_held.name)
		self.assertEqual(frappe.db.get_value("Commera Gift Card", purchased_held, "status"), "Active")

	def test_end_to_end_gl_reconciliation_invariant_across_full_lifecycle(self):
		from commera.api.admin.refunds import create_order_refund
		from commera.gift_cards.accounting import get_gift_card_liability_gl_balance
		from commera.gift_cards.codes import get_gift_card_secret_code
		from commera.gift_cards.ledger import disable as disable_gift_card
		from commera.gift_cards.ledger import expire_overdue_gift_cards
		from commera.gift_cards.queries import get_liability_summary
		from commera.orders.refunds import cancel_shopper_order

		baseline_gl = get_gift_card_liability_gl_balance(self.company)
		baseline_cards = flt(get_liability_summary()["outstanding_liability"], 2)

		def assert_gl_reconciles(stage: str):
			current_gl = flt(get_gift_card_liability_gl_balance(self.company) - baseline_gl, 2)
			current_cards = flt(get_liability_summary()["outstanding_liability"] - baseline_cards, 2)
			self.assertEqual(
				current_cards,
				current_gl,
				f"GL mismatch at stage '{stage}': cards={current_cards} vs gl={current_gl}",
			)

		frappe.set_user(self.admin_user)
		gc_product = create_gift_card_product(
			title=f"ZZ GL Recon GC {frappe.generate_hash(length=6)}",
			denominations=[100],
			publish=1,
		)
		gc_item = gc_product["variants"][0]["item_code"]
		frappe.set_user("Administrator")

		# 1. Purchase gift card at face value (+100)
		order_purchase, _ = self.place_split_order(item_code=gc_item, qty=1)
		purchased_card = frappe.db.get_value(
			"Commera Gift Card", {"sales_order": order_purchase.name, "source": "Purchased"}, "name"
		)
		self.assertTrue(get_gift_card_secret_code(purchased_card))
		assert_gl_reconciles("1. purchase at face value")

		# 2. Discounted purchase (+100 face value sold for 80 via targeted discount)
		frappe.db.set_single_value("Commera Gift Card Settings", "allow_targeted_discounts_on_gift_cards", 1)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")
		promo_code = f"zzgc20{frappe.generate_hash(length=6)}"
		promo = frappe.get_doc(
			{
				"doctype": "Commera Discount",
				"title": f"ZZ Targeted GC {frappe.generate_hash(length=6)}",
				"method": "Code",
				"discount_type": "Amount Off Products",
				"applies_to": "Specific Products",
				"value_type": "Fixed Amount",
				"value": 20.0,
				"currency": self.currency,
				"enabled": 1,
				"targets": [{"role": "Applies To", "target_type": "Item", "target": gc_item}],
			}
		)
		promo.flags.code = promo_code
		promo.insert(ignore_permissions=True)

		shopper_disc = self.create_shopper()
		frappe.set_user(shopper_disc)
		cart_sdk.add_lines([{"item_code": gc_item, "qty": 1}])
		cart_sdk.add_discount_code(promo_code)
		checkout_sdk.set_addresses(BILLING_ADDRESS)
		state_disc = checkout_sdk.get()
		self.assertEqual(flt(state_disc["summary"]["amount_due"], 2), 80.0)
		stub_stripe = StubStripeClient()
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			checkout_sdk.start_payment(
				TEST_GATEWAY, expected_total=80.0, expected_version=state_disc["version"]
			)
		frappe.set_user("Administrator")
		pr_disc = frappe.get_doc(
			"Gateway Payment Request",
			frappe.db.get_value(
				"Gateway Payment Request",
				{"ref_doctype": "Quotation", "ref_docname": state_disc["cart"]},
				"name",
			),
		)
		StubStripeClient.pay(pr_disc.order_ref)
		with patch(
			"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
			return_value=stub_stripe,
		):
			pr_disc.status = "Paid"
			pr_disc.save(ignore_permissions=True)
		order_disc_purchase = pr_disc.reload().ref_docname
		assert_gl_reconciles("2. discounted gift card purchase")

		# 3. Manual issuance (+200)
		manual_card, manual_code = self.issue_card(200.0, note="VIP gift")
		assert_gl_reconciles("3. manual issue")

		# 4. Partial 100% gift card redemption (-118 on 200 manual card -> 82 left)
		order_full_gc, _ = self.place_split_order(gift_card_codes=[manual_code], tax_rate=18.0)
		assert_gl_reconciles("4. 100% gift card redemption")

		# 5. Split-tender redemption (-82 remaining manual card + 18 gateway on 100 order)
		order_split, _ = self.place_split_order(gift_card_codes=[manual_code])
		assert_gl_reconciles("5. split-tender redemption")

		# 6. Partial split refund (+10 gateway, +30 back to manual card)
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			create_order_refund(
				order_split.name,
				gateway_amount=10.0,
				gift_card_allocations=[{"gift_card": manual_card, "amount": 30.0}],
			)
		assert_gl_reconciles("6. partial split refund")

		# 7. Full shopper cancellation on 100% GC order (+118 back to manual card)
		shopper_full = frappe.db.get_value("Sales Order", order_full_gc.name, "owner")
		frappe.set_user(shopper_full)
		cancel_shopper_order(order_full_gc.name)
		frappe.set_user("Administrator")
		assert_gl_reconciles("7. full shopper cancellation")

		# 8. Refund as new gift card (+25 new card on remaining split order)
		create_order_refund(order_split.name, amount=25.0, refund_as_gift_card=1)
		assert_gl_reconciles("8. refund as new gift card")

		# 9. Unused discounted-purchase refund (-100 card auto-disabled + Credit Note + promo JE reversed!)
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			create_order_refund(order_disc_purchase)
		assert_gl_reconciles("9. unused discounted-purchase refund")

		# 10. Expiry (keeps liability) + Disable with breakage recognition (clears liability)
		frappe.db.set_value("Commera Gift Card", purchased_card, "expires_on", add_days(today(), -1))
		expire_overdue_gift_cards()
		assert_gl_reconciles("10a. expiry before breakage")
		disable_gift_card(purchased_card, reason="Expired breakage", recognize_breakage=1)
		assert_gl_reconciles("10b. disable with breakage recognition")


class TestGiftCardEmailsAndInvoicePrint(GiftCardCheckoutBase):
	def test_gateway_insert_failure_releases_holds_without_leaking_reserved_amount(self):
		self.enable_stripe_gateway()
		card_name, card_code = self.issue_card(50.0)
		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		add_gift_card_to_session_cart(card_code)
		state = checkout_sdk.set_addresses(BILLING_ADDRESS)

		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.create_session",
				side_effect=RuntimeError("stripe timeout"),
			),
			patch.object(frappe.db, "commit"),
			# Without the real commit, a real rollback would also undo the holds under test.
			patch.object(frappe.db, "rollback"),
		):
			with self.assertRaisesRegex(RuntimeError, "stripe timeout"):
				checkout_sdk.start_payment(
					TEST_GATEWAY, expected_total=50.0, expected_version=state["version"]
				)

		frappe.set_user("Administrator")
		self.assertEqual(flt(frappe.db.get_value("Commera Gift Card", card_name, "reserved_amount"), 2), 0.0)
		self.assertEqual(
			frappe.db.count("Commera Gift Card Hold", {"gift_card": card_name, "status": "Active"}), 0
		)

	def test_confirmation_email_refund_email_and_pdf_invoice_show_gift_card_breakdown(self):
		from commera.api.admin.refunds import create_order_refund
		from commera.emails.notifications import (
			INVOICE_PRINT_FORMAT,
			get_order_context,
			render_customer_email,
			seed_customer_emails,
			send,
		)
		from commera.localization.formatter import email_money
		from commera.orders.print_views import ORDER_PRINT_FORMAT
		from commera.sdk.events import CommeraEvent
		from commera.tests.test_customer_emails import TestCustomerEmails

		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		seed_customer_emails()

		card_name, card_code = self.issue_card(50.0)
		last_four = frappe.db.get_value("Commera Gift Card", card_name, "last_characters")
		shopper = self.create_shopper()
		order, _pr = self.place_split_order(
			shopper=shopper, qty=1, gift_card_codes=[card_code], tax_rate=18.0
		)  # 100 + 18 tax = 118 total: 50 GC + 68 Gateway

		# 1. Order confirmation email shows masked gift card + gateway while keeping tax & total accurate.
		confirmation = render_customer_email("order_confirmation", get_order_context(order))
		self.assertIn(last_four, confirmation["html"])
		self.assertIn(email_money(50.0, order.currency), confirmation["html"])
		self.assertIn(email_money(68.0, order.currency), confirmation["html"])
		self.assertIn(email_money(118.0, order.currency), confirmation["html"])
		self.assertIn(email_money(18.0, order.currency), confirmation["html"])
		self.assertNotIn(card_code, confirmation["html"])

		# 2. Commera Invoice PDF print HTML shows full taxed breakdown + gift card & gateway tenders.
		invoice_name = frappe.db.get_value(
			"Sales Invoice Item", {"sales_order": order.name, "docstatus": 1}, "parent"
		)
		invoice_html = frappe.get_print("Sales Invoice", invoice_name, print_format=INVOICE_PRINT_FORMAT)
		self.assertIn(last_four, invoice_html)
		self.assertIn(email_money(50.0, order.currency), invoice_html)
		self.assertIn(email_money(68.0, order.currency), invoice_html)
		self.assertIn(email_money(118.0, order.currency), invoice_html)
		self.assertIn("ZZ GC VAT", invoice_html)
		self.assertNotIn(card_code, invoice_html)

		# 3. Order confirmation PDF print HTML also shows gift card tender breakdown.
		order_pdf_html = frappe.get_print("Sales Order", order.name, print_format=ORDER_PRINT_FORMAT)
		self.assertIn(last_four, order_pdf_html)
		self.assertIn(email_money(50.0, order.currency), order_pdf_html)

		# 4. Order refunded email renders for Gift Card refund (and includes masked gift card!).
		refund_result = create_order_refund(
			order.name,
			gift_card_allocations=[{"gift_card": card_name, "amount": 20.0}],
		)
		gc_pe = refund_result["gift_card_refunds"][0]["payment_entry"]
		send(
			CommeraEvent(
				id=f"{order.name}-order_refunded-{gc_pe}",
				name="order_refunded",
				reference_doctype="Sales Order",
				reference_name=order.name,
				data={"payment_entry": gc_pe, "amount": 20.0},
				created_at=now_datetime(),
			)
		)
		queued = TestCustomerEmails.get_queued_emails(self, order.name)
		refund_emails = [row for row in queued if "refund" in row["subject"].lower()]
		self.assertEqual(len(refund_emails), 1)
		self.assertIn(last_four, refund_emails[0]["html"])
		self.assertIn(email_money(20.0, order.currency), refund_emails[0]["html"])
		self.assertNotIn(card_code, refund_emails[0]["html"])

	def test_a_returned_item_is_not_suggested_again_after_a_refund_as_a_new_gift_card(self):
		from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry

		from commera.api.admin.refunds import create_order_refund, get_sales_order_refund_status
		from commera.tests.test_return_credit_notes import return_items, ship

		card_name, card_code = self.issue_card(40.0)
		order, _request = self.place_split_order(qty=2, gift_card_codes=[card_code])
		make_stock_entry(
			item_code=self.item, qty=2, to_warehouse=order.items[0].warehouse, company=order.company, rate=10
		)
		return_items(ship(order), 1)
		status = get_sales_order_refund_status(order.name)
		self.assertEqual(status["returned_refundable"], 100.0)
		self.assertEqual(status["gateway_refundable"], 160.0)

		stub_stripe = StubStripeClient()
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			# An amount without a split goes to the original payment first, then to the gift cards.
			first = create_order_refund(order.name, amount=30.0)
			self.assertTrue(first["gateway_payment_entry"])
			self.assertEqual(first["gift_card_refunds"], [])
			self.assertEqual(get_sales_order_refund_status(order.name)["returned_refundable"], 70.0)
			create_order_refund(order.name, amount=70.0, refund_as_gift_card=1)

		status = get_sales_order_refund_status(order.name)
		self.assertEqual(status["returned_refundable"], 0.0)
		self.assertEqual(status["total_refundable"], 100.0)
		self.assertEqual(flt(frappe.db.get_value("Commera Gift Card", card_name, "balance"), 2), 0.0)

	def place_mixed_order(
		self, lines: list[dict], *, shopper: str | None = None, discount_code: str | None = None
	):
		self.enable_stripe_gateway()
		shopper = shopper or self.create_shopper()
		frappe.set_user(shopper)
		cart_sdk.add_lines(lines)
		if discount_code:
			cart_sdk.add_discount_code(discount_code)
		checkout_sdk.set_addresses(BILLING_ADDRESS)
		quotation = get_cart_quotation()
		state = checkout_sdk.get()
		due = flt(state["summary"]["amount_due"], 2)

		stub_stripe = StubStripeClient()
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			checkout_sdk.start_payment(TEST_GATEWAY, expected_total=due, expected_version=state["version"])

		frappe.set_user("Administrator")
		pr_name = frappe.db.get_value(
			"Gateway Payment Request",
			{"ref_doctype": "Quotation", "ref_docname": quotation.name, "status": "Pending"},
			"name",
		)
		pr = frappe.get_doc("Gateway Payment Request", pr_name)
		StubStripeClient.pay(pr.order_ref)
		with patch(
			"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
			return_value=stub_stripe,
		):
			pr.status = "Paid"
			pr.save(ignore_permissions=True)
		pr.reload()
		return frappe.get_doc("Sales Order", pr.ref_docname), pr

	def test_mixed_order_partial_physical_refunds_sequential_returns_and_post_commit_relocking(self):
		from commera.api.admin.refunds import create_order_refund, get_sales_order_refund_status
		from commera.gift_cards.accounting import get_gift_card_liability_gl_balance
		from commera.gift_cards.ledger import debit as debit_gift_card
		from commera.gift_cards.refunds import make_sales_return, revoke_purchased_gift_cards_for_refund

		frappe.set_user(self.admin_user)
		gc_product = create_gift_card_product(
			title=f"ZZ Mixed GC {frappe.generate_hash(length=6)}",
			denominations=[100],
			publish=1,
		)
		gc_item = gc_product["variants"][0]["item_code"]
		frappe.set_user("Administrator")
		shirt = self.create_item(sale_rate=50.0)
		self.list_item(shirt)

		# Case 1: Mixed order ($50 shirt + $100 GC = $150) — partial physical refund keeps GC active,
		# then physical return Credit Note followed by later GC refund reconciles Liability GL to 0!
		baseline_gl = get_gift_card_liability_gl_balance(self.company)
		order_one, _pr1 = self.place_mixed_order(
			[{"item_code": shirt, "qty": 1}, {"item_code": gc_item, "qty": 1}]
		)
		card_one = frappe.db.get_value(
			"Commera Gift Card", {"sales_order": order_one.name, "source": "Purchased"}, "name"
		)
		self.assertEqual(flt(get_gift_card_liability_gl_balance(self.company) - baseline_gl, 2), 100.0)

		status_one = get_sales_order_refund_status(order_one.name)
		self.assertTrue(status_one["is_mixed_order"])
		self.assertEqual(flt(status_one["non_gift_card_refundable"], 2), 50.0)
		self.assertEqual(len(status_one["purchased_gift_cards"]), 1)

		stub_stripe = StubStripeClient()
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			partial = create_order_refund(order_one.name, amount=50.0)
		self.assertEqual(partial["disabled_purchased_cards"], [])
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", card_one, ["status", "balance"]),
			("Active", 100.0),
		)
		self.assertEqual(flt(get_gift_card_liability_gl_balance(self.company) - baseline_gl, 2), 100.0)

		# Submit a return Sales Invoice for ONLY the physical shirt against the original invoice.
		invoice_name = frappe.db.get_value(
			"Sales Invoice Item", {"sales_order": order_one.name, "docstatus": 1}, "parent"
		)
		shirt_return = make_sales_return(invoice_name)
		shirt_return.update_stock = 0
		shirt_return.items = [row for row in shirt_return.items if not cint(row.get("commera_is_gift_card"))]
		for idx, row in enumerate(shirt_return.items, start=1):
			row.idx = idx
		shirt_return.calculate_taxes_and_totals()
		shirt_return.insert(ignore_permissions=True)
		shirt_return.submit()

		# Now refund the remaining $100 (the gift card) -> creates partial GC Credit Note despite prior return!
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			later_gc_refund = create_order_refund(order_one.name, amount=100.0)
		self.assertIn(card_one, later_gc_refund["disabled_purchased_cards"])
		self.assertTrue(later_gc_refund["credit_note"])
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", card_one, ["status", "balance"]),
			("Disabled", 0.0),
		)
		self.assertEqual(flt(get_gift_card_liability_gl_balance(self.company) - baseline_gl, 2), 0.0)

		# Case 2: Mixed order where the $100 GC was ALREADY SPENT -> $50 physical refund still succeeds!
		order_two, _pr2 = self.place_mixed_order(
			[{"item_code": shirt, "qty": 1}, {"item_code": gc_item, "qty": 1}]
		)
		card_two = frappe.db.get_value(
			"Commera Gift Card", {"sales_order": order_two.name, "source": "Purchased"}, "name"
		)
		debit_gift_card(card_two, 40.0, transaction_type="Redeem", post_gl=0, note="Spent 40")

		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			shirt_only = create_order_refund(order_two.name, amount=50.0)
		self.assertEqual(shirt_only["disabled_purchased_cards"], [])
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", card_two, ["status", "balance"]),
			("Active", 60.0),
		)

		# Attempting to refund more now (eating into the spent gift card) is blocked!
		with self.assertRaisesRegex(frappe.ValidationError, "40"):
			create_order_refund(order_two.name, amount=50.0)

		# Case 3: refund_as_gift_card=1 on a mixed order credits BOTH the disabled GC and the physical item!
		gl_before_case3 = get_gift_card_liability_gl_balance(self.company)
		order_three, _pr3 = self.place_mixed_order(
			[{"item_code": shirt, "qty": 1}, {"item_code": gc_item, "qty": 1}]
		)
		card_three = frappe.db.get_value(
			"Commera Gift Card", {"sales_order": order_three.name, "source": "Purchased"}, "name"
		)
		as_gc = create_order_refund(order_three.name, amount=150.0, refund_as_gift_card=1)
		self.assertIn(card_three, as_gc["disabled_purchased_cards"])
		self.assertEqual(flt(as_gc["issued_gift_card"]["balance"], 2), 150.0)
		# Original $100 card disabled & reversed (-100), new $150 refund card issued (+150), physical $50 credited to Sales!
		self.assertEqual(
			flt(get_gift_card_liability_gl_balance(self.company) - gl_before_case3, 2),
			150.0,
		)

		# Case 4: Post-commit re-locking catches a race where a card is spent between validation and disable.
		order_four, _pr4 = self.place_mixed_order(
			[{"item_code": shirt, "qty": 1}, {"item_code": gc_item, "qty": 1}]
		)
		card_four_row = frappe.db.get_value(
			"Commera Gift Card",
			{"sales_order": order_four.name, "source": "Purchased"},
			[
				"name",
				"last_characters",
				"status",
				"currency",
				"initial_value",
				"balance",
				"reserved_amount",
				"sales_order_item",
			],
			as_dict=True,
		)
		# Simulate post-commit concurrent redemption after pre-commit snapshot was taken.
		debit_gift_card(
			card_four_row.name, 20.0, transaction_type="Redeem", post_gl=0, note="Concurrent spend"
		)
		with self.assertRaisesRegex(frappe.ValidationError, "20"):
			revoke_purchased_gift_cards_for_refund(order_four.name, [card_four_row], reverse_invoice_gl=False)
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", card_four_row.name, ["status", "balance"]),
			("Active", 80.0),
		)

	def test_three_decimal_currency_hold_create_and_release_leaves_zero_reserved_drift(self):
		from commera.gift_cards.redemption import (
			HOLD_RELEASED,
			_create_holds_for_quotation,
			_release_holds_by_names,
		)

		card_name, _code = self.issue_card(50.0, currency="KWD", post_gl=0)
		frappe.db.set_value("Commera Gift Card", card_name, {"initial_value": 10.125, "balance": 10.125})

		frappe.set_user(self.shopper)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		checkout_sdk.set_addresses(BILLING_ADDRESS)
		quotation = get_cart_quotation()
		frappe.set_user("Administrator")
		quotation.currency = "KWD"

		hold_names = _create_holds_for_quotation(
			quotation,
			[{"gift_card": card_name, "amount": 10.125, "masked_code": "•••• KWD1"}],
			ttl_minutes=15,
		)
		self.assertEqual(len(hold_names), 1)
		self.assertEqual(
			flt(frappe.db.get_value("Commera Gift Card", card_name, "reserved_amount"), 3), 10.125
		)

		released = _release_holds_by_names(hold_names, target_status=HOLD_RELEASED)
		self.assertEqual(released, hold_names)
		self.assertEqual(flt(frappe.db.get_value("Commera Gift Card", card_name, "reserved_amount"), 3), 0.0)


class TestGiftCardRefundSafety(GiftCardCheckoutBase):
	place_mixed_order = TestGiftCardEmailsAndInvoicePrint.place_mixed_order

	def refund(self, order_name: str, **values) -> dict:
		from commera.api.admin.refunds import create_order_refund

		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=StubStripeClient(),
			),
			patch.object(frappe.db, "commit"),
		):
			return create_order_refund(order_name, **values)

	def make_gift_card_items(self, denominations: list[int]) -> list[str]:
		frappe.set_user(self.admin_user)
		product = create_gift_card_product(
			title=f"ZZ Safety GC {frappe.generate_hash(length=6)}", denominations=denominations, publish=1
		)
		frappe.set_user("Administrator")
		return [row["item_code"] for row in product["variants"]]

	def make_gift_card_discount(self, item_codes: list[str], percentage: float) -> str:
		frappe.db.set_single_value("Commera Gift Card Settings", "allow_targeted_discounts_on_gift_cards", 1)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")
		discount = frappe.get_doc(
			{
				"doctype": "Commera Discount",
				"title": f"ZZ Safety Discount {frappe.generate_hash(length=6)}",
				"method": "Code",
				"discount_type": "Amount Off Products",
				"applies_to": "Specific Products",
				"value_type": "Percentage",
				"value": percentage,
				"enabled": 1,
				"targets": [
					{"role": "Applies To", "target_type": "Item", "target": item_code}
					for item_code in item_codes
				],
			}
		)
		discount.flags.code = f"zzsafe{frappe.generate_hash(length=6)}"
		discount.insert(ignore_permissions=True)
		return discount.flags.code

	def read_card_state(self, order_name: str, item_code: str) -> tuple:
		return frappe.db.get_value(
			"Commera Gift Card", {"sales_order": order_name, "item_code": item_code}, ["status", "balance"]
		)

	def read_account_balances(self) -> tuple[float, float]:
		"""Gift Card Liability as a credit, and Promotional Expense as a debit."""
		from commera.gift_cards.gl import get_account_net_credit

		accounts = ensure_gift_card_accounting(self.company)
		return (
			get_account_net_credit(self.company, accounts["liability_account"]),
			-get_account_net_credit(self.company, accounts["promotional_expense_account"]),
		)

	def test_an_order_for_a_used_gift_card_has_nothing_to_refund_not_even_its_tax(self):
		from commera.api.admin.refunds import get_sales_order_refund_status
		from commera.gift_cards.ledger import debit as debit_gift_card

		(gift_card_item,) = self.make_gift_card_items([100])
		# Rates set on the product before this was refused left tax on the card's own line.
		for name in (gift_card_item, frappe.db.get_value("Item", gift_card_item, "variant_of")):
			frappe.db.delete("Item Tax", {"parenttype": "Item", "parent": name})
			frappe.clear_document_cache("Item", name)
		order, _request = self.place_split_order(item_code=gift_card_item, tax_rate=5.0)
		self.assertEqual(flt(order.grand_total, 2), 105.0)

		status = get_sales_order_refund_status(order.name)
		self.assertIs(status["can_refund"], True)
		self.assertEqual(status["non_gift_card_refundable"], 0)
		self.assertEqual(status["purchased_gift_cards"][0]["amount"], 105)

		card = frappe.db.get_value("Commera Gift Card", {"sales_order": order.name}, "name")
		debit_gift_card(card, 35.0, transaction_type="Redeem", post_gl=0, note="Spent part")
		status = get_sales_order_refund_status(order.name)
		self.assertIs(status["can_refund"], False)
		self.assertIn("35", status["reason"])
		self.assertIs(status["purchased_gift_cards"][0]["is_used"], True)
		for values in ({"amount": 5}, {"amount": 5, "sales_order_items": []}, {"refund_as_gift_card": 1}):
			with self.subTest(**values), self.assertRaisesRegex(frappe.ValidationError, "35"):
				self.refund(order.name, **values)

	def test_a_used_gift_card_leaves_the_other_items_refundable(self):
		from commera.api.admin.refunds import get_sales_order_refund_status
		from commera.gift_cards.ledger import debit as debit_gift_card

		(gift_card_item,) = self.make_gift_card_items([100])
		shirt = self.create_item(sale_rate=50.0)
		self.list_item(shirt)
		order, _request = self.place_mixed_order(
			[{"item_code": shirt, "qty": 1}, {"item_code": gift_card_item, "qty": 1}]
		)
		card = frappe.db.get_value("Commera Gift Card", {"sales_order": order.name}, "name")
		debit_gift_card(card, 100.0, transaction_type="Redeem", post_gl=0, note="Spent")

		status = get_sales_order_refund_status(order.name)
		self.assertIs(status["can_refund"], True)
		self.assertEqual(status["non_gift_card_refundable"], 50)
		self.assertEqual(self.refund(order.name, amount=50, sales_order_items=[])["total_refunded"], 50)
		self.assertIs(get_sales_order_refund_status(order.name)["can_refund"], False)

	def test_a_refund_smaller_than_the_gift_cards_it_disables_is_refused(self):
		(gift_card_item,) = self.make_gift_card_items([100])
		pure_order, _request = self.place_mixed_order([{"item_code": gift_card_item, "qty": 1}])
		shirt = self.create_item(sale_rate=50.0)
		self.list_item(shirt)
		mixed_order, _request = self.place_mixed_order(
			[{"item_code": shirt, "qty": 1}, {"item_code": gift_card_item, "qty": 1}]
		)
		detail = next(row.name for row in mixed_order.items if row.item_code == gift_card_item)

		refused = (
			(pure_order, {"amount": 10}),
			(pure_order, {"amount": 10, "refund_as_gift_card": 1}),
			(mixed_order, {"amount": 60}),
			(mixed_order, {"amount": 50, "sales_order_items": [detail]}),
		)
		for order, values in refused:
			with self.subTest(order=order.name, **values):
				with self.assertRaisesRegex(frappe.ValidationError, "Refund at least .*100"):
					self.refund(order.name, **values)
				self.assertEqual(self.read_card_state(order.name, gift_card_item), ("Active", 100.0))
				self.assertFalse(
					frappe.db.exists("Sales Invoice", {"is_return": 1, "customer": order.customer})
				)

		covered = self.refund(mixed_order.name, amount=100, sales_order_items=[detail])
		self.assertEqual(len(covered["disabled_purchased_cards"]), 1)

	def test_refund_cap_error_uses_singular_and_plural_gift_card_item_copy(self):
		from commera.gift_cards.refunds import _format_refund_cap_error

		self.assertEqual(
			_format_refund_cap_error("₹50.00", untargeted_items=1, untargeted_cards=1),
			"Refund amount exceeds the ₹50.00 refundable without disabling an additional purchased gift card. Include the purchased gift card item to refund more.",
		)
		self.assertEqual(
			_format_refund_cap_error("₹50.00", untargeted_items=1, untargeted_cards=2),
			"Refund amount exceeds the ₹50.00 refundable without disabling additional purchased gift cards. Include the purchased gift card item to refund more.",
		)
		self.assertEqual(
			_format_refund_cap_error("₹50.00", untargeted_items=2, untargeted_cards=2),
			"Refund amount exceeds the ₹50.00 refundable without disabling additional purchased gift cards. Include the purchased gift card items to refund more.",
		)

	def test_an_expired_card_takes_no_refund_and_its_share_goes_to_a_new_card(self):
		from commera.api.admin.refunds import get_sales_order_refund_status
		from commera.gift_cards.refunds import credit_gift_card_for_refund
		from commera.orders.refunds import get_multi_tender_refund_plan, lock_receipt_gateway_requests

		card_name, card_code = self.issue_card(40.0)
		order, _request = self.place_split_order(gift_card_codes=[card_code])
		frappe.db.set_value("Commera Gift Card", card_name, "expires_on", add_days(today(), -1))

		status = get_sales_order_refund_status(order.name)
		self.assertIs(status["gift_cards_enabled"], True)
		self.assertEqual((status["gateway_refundable"], status["total_refundable"]), (60, 100))
		self.assertEqual(status["gift_cards"][0]["refundable"], 0)
		self.assertIs(status["gift_cards"][0]["is_expired"], True)

		for values in ({}, {"gift_card_allocations": [{"gift_card": card_name, "amount": 40}]}):
			with self.subTest(**values), self.assertRaisesRegex(frappe.ValidationError, "has expired"):
				self.refund(order.name, **values)
		with self.assertRaisesRegex(frappe.ValidationError, "has expired"):
			credit_gift_card_for_refund(
				order.name, card_name, 40, submit_payment_entry=lambda: self.fail("paid an expired card")
			)
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be fully refunded online"):
			get_multi_tender_refund_plan(
				order.name, gateway_requests=lock_receipt_gateway_requests(order.name), cancelling=True
			)

		reissued = self.refund(
			order.name, amount=40, expected_version=status["version"], refund_as_gift_card=1
		)
		self.assertEqual((reissued["issued_gift_card"]["balance"], reissued["total_refunded"]), (40, 40))
		self.assertEqual(frappe.db.get_value("Commera Gift Card", card_name, "balance"), 0)

		after = get_sales_order_refund_status(order.name)
		self.assertEqual((after["gateway_refundable"], after["total_refundable"]), (60, 60))
		self.assertEqual(self.refund(order.name)["total_refunded"], 60)

	def test_an_order_paid_only_with_an_expired_card_is_refundable_as_a_new_card(self):
		from commera.api.admin.refunds import get_sales_order_refund_status

		card_name, card_code = self.issue_card(100.0)
		order, _request = self.place_split_order(gift_card_codes=[card_code])
		frappe.db.set_value("Commera Gift Card", card_name, "expires_on", add_days(today(), -1))

		status = get_sales_order_refund_status(order.name)
		self.assertTrue(status["can_refund"])
		self.assertEqual((status["gateway_refundable"], status["total_refundable"]), (0, 100))
		self.assertEqual(self.refund(order.name, refund_as_gift_card=1)["issued_gift_card"]["balance"], 100)

		# With gift cards off there is nothing left to refund to, as for a disabled card.
		second_card, second_code = self.issue_card(100.0)
		second_order, _request = self.place_split_order(gift_card_codes=[second_code])
		frappe.db.set_value("Commera Gift Card", second_card, "expires_on", add_days(today(), -1))
		self.enable_gift_cards(enabled=0)
		refused = get_sales_order_refund_status(second_order.name)
		self.assertIs(refused["can_refund"], False)
		self.assertIs(refused["gift_cards_enabled"], False)

	def test_returning_one_discounted_gift_card_reverses_only_its_share_of_the_discount(self):
		small, large = self.make_gift_card_items([50, 100])
		code = self.make_gift_card_discount([small, large], percentage=20)
		liability, expense = self.read_account_balances()

		def assert_balances(expected_liability, expected_expense):
			current_liability, current_expense = self.read_account_balances()
			self.assertEqual(flt(current_liability - liability, 2), expected_liability)
			self.assertEqual(flt(current_expense - expense, 2), expected_expense)

		order, _request = self.place_mixed_order(
			[{"item_code": small, "qty": 1}, {"item_code": large, "qty": 1}], discount_code=code
		)
		self.assertEqual(flt(order.grand_total, 2), 120)
		assert_balances(150, 30)

		details = {row.item_code: row.name for row in order.items}
		self.refund(order.name, amount=40, sales_order_items=[details[small]])
		self.assertEqual(self.read_card_state(order.name, large), ("Active", 100.0))
		assert_balances(100, 20)

		self.refund(order.name, amount=80, sales_order_items=[details[large]])
		assert_balances(0, 0)

	def test_returning_one_of_two_discounted_cards_on_a_line_matches_the_card_left(self):
		from commera.gift_cards.refunds import revoke_purchased_gift_cards_for_refund

		(item_code,) = self.make_gift_card_items([100])
		code = self.make_gift_card_discount([item_code], percentage=20)
		liability, expense = self.read_account_balances()
		order, _request = self.place_mixed_order([{"item_code": item_code, "qty": 2}], discount_code=code)
		cards = [
			frappe.get_doc("Commera Gift Card", name)
			for name in frappe.get_all("Commera Gift Card", {"sales_order": order.name}, pluck="name")
		]
		self.assertEqual(len(cards), 2)

		for card, expected in zip(cards, ((100, 20), (0, 0)), strict=True):
			revoke_purchased_gift_cards_for_refund(order.name, [card], reverse_invoice_gl=True)
			current_liability, current_expense = self.read_account_balances()
			self.assertEqual(
				(flt(current_liability - liability, 2), flt(current_expense - expense, 2)), expected
			)

	def test_a_foreign_currency_gift_card_settles_its_invoice_in_company_currency(self):
		from commera.gift_cards.gl import get_account_net_credit, post_gift_card_payment_entry
		from commera.tests.test_admin_customers import make_customer

		frappe.db.set_single_value(
			"Accounts Settings", "allow_multi_currency_invoices_against_single_party_account", 1
		)
		company_currency = frappe.get_cached_value("Company", self.company, "default_currency")
		foreign = "USD" if company_currency != "USD" else "EUR"
		customer = make_customer(name="ZZ Foreign Gift Card Buyer")
		liability_account = ensure_gift_card_accounting(self.company)["liability_account"]

		# (amounts paid by card, outstanding left in company currency)
		for payments, expected_outstanding in (((100,), 0), ((40,), 4800), ((40, 60), 0)):
			with self.subTest(payments=payments):
				invoice = frappe.get_doc(
					{
						"doctype": "Sales Invoice",
						"company": self.company,
						"customer": customer,
						"currency": foreign,
						"conversion_rate": 80,
						"ignore_pricing_rule": 1,
						"items": [{"item_code": self.item, "qty": 1, "rate": 100}],
					}
				)
				invoice.insert(ignore_permissions=True)
				invoice.submit()
				self.assertEqual(flt(invoice.outstanding_amount, 2), 8000)

				before = get_account_net_credit(self.company, liability_account)
				for amount in payments:
					payment = post_gift_card_payment_entry(invoice, amount)
					self.assertEqual(flt(payment.received_amount, 2), amount * 80)
					self.assertEqual(flt(payment.unallocated_amount, 2), 0)
					invoice.reload()
				self.assertEqual(flt(invoice.outstanding_amount, 2), expected_outstanding)
				self.assertEqual(
					flt(before - get_account_net_credit(self.company, liability_account), 2),
					sum(payments) * 80,
				)
