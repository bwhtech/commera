"""Retail checkout keeps its amounts while the tax summary, billing identity and order confirmation move
into shared modules. These cases pin the current output for a store with no tax settings of its own."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.data import flt

from commera.api.admin.orders import confirm_order
from commera.api.storefront.browser_checkout import generate_quotation_for_cart
from commera.checkout.charges import get_charge_lines
from commera.checkout.summary import get_charge_summary
from commera.orders.confirmation import on_sales_order_submit, run_handler
from commera.taxes.billing import get_billing_identity
from commera.taxes.summary import summarize_taxes
from commera.tests import test_market_orders
from commera.tests.test_cod_invoicing import make_cod_order
from commera.tests.test_market_taxes import MarketTaxTestCase

HANDLER = "commera.tests.test_checkout_tax_summary.record_confirmation"
confirmed: list[str] = []


def record_confirmation(sales_order: str):
	confirmed.append(sales_order)


def get_pending_confirmations() -> list[str]:
	return [
		callback.args[1]
		for callback in frappe.db.after_commit._functions
		if getattr(callback, "func", None) is run_handler
	]


class TestTaxSummary(IntegrationTestCase):
	def test_added_and_included_taxes_are_summarized_apart(self):
		summary = summarize_taxes(
			[
				{"label": "VAT 10%", "amount": 30, "included": False},
				{"label": "Levy", "amount": 5, "included": False},
				{"label": "Duty", "amount": 12.5, "included": True},
				{"label": "Zero", "amount": 0, "included": True},
			]
		)

		self.assertEqual(summary["added"]["total"], 35)
		self.assertEqual(summary["added"]["label"], "Tax")
		self.assertEqual([line["label"] for line in summary["added"]["lines"]], ["VAT 10%", "Levy"])
		self.assertEqual(
			summary["included"],
			{"label": "Duty", "total": 12.5, "lines": [{"label": "Duty", "amount": 12.5}]},
		)

	def test_no_tax_gives_no_groups(self):
		self.assertEqual(summarize_taxes([]), {"added": None, "included": None})


class TestRetailTaxAmounts(MarketTaxTestCase):
	"""The market's template taxes the 300 item. Charge lines keep the shape the storefront reads."""

	def test_an_exclusive_template_keeps_its_charge_lines_and_adds_one_summary_line(self):
		self.set_market_template(self.make_template(10))

		quotation = self.quote_in_market()
		summary = get_charge_summary(quotation)

		self.assertEqual(summary["taxes"], [{"description": "VAT 10%", "amount": 30}])
		self.assertEqual(summary["tax_summary"]["added"]["total"], 30)
		self.assertIsNone(summary["tax_summary"]["included"])
		self.assertEqual((summary["subtotal"], summary["total"]), (300, 330))

	def test_an_inclusive_template_keeps_its_label_and_summarizes_as_included(self):
		self.set_market_template(self.make_template(10, inclusive=1))

		quotation = self.quote_in_market()
		summary = get_charge_summary(quotation)

		self.assertEqual(summary["taxes"][0]["description"], "VAT 10% (included)")
		self.assertTrue(summary["taxes"][0]["included"])
		self.assertEqual(flt(summary["tax_summary"]["included"]["total"], 2), 27.27)
		self.assertEqual(summary["tax_summary"]["included"]["lines"][0]["label"], "VAT 10%")
		self.assertEqual(summary["total"], 300)

	def test_an_order_reads_the_same_summary_without_a_quotation(self):
		self.set_market_template(self.make_template(10))
		quotation = self.quote_in_market()

		lines = get_charge_lines(quotation.taxes, quotation.shipping_rule)

		self.assertEqual(lines["tax_summary"], get_charge_summary(quotation)["tax_summary"])

	def test_the_primary_market_still_charges_no_tax_without_a_rule(self):
		self.make_template(5, is_default=1)
		self.sign_in_shopper()
		self.add(self.item_code)

		quotation = generate_quotation_for_cart({})

		self.assertEqual((quotation.taxes, quotation.grand_total), ([], 80))
		self.assertEqual(get_charge_summary(quotation)["tax_summary"], {"added": None, "included": None})


class TestBillingIdentity(IntegrationTestCase):
	def test_an_order_bills_its_customer_and_their_tax_id(self):
		doc = frappe._dict(customer_name="Asha Rao", tax_id="VAT-1")
		self.assertEqual(
			get_billing_identity(doc), {"name": "Asha Rao", "tax_id": "VAT-1", "is_business": False}
		)

	def test_an_order_without_a_tax_id_bills_a_person(self):
		self.assertEqual(get_billing_identity(frappe._dict(customer_name="Asha"))["tax_id"], None)


@patch("commera.orders.confirmation.get_handlers", return_value=[HANDLER])
class TestPaidOrderConfirmation(test_market_orders.TestPaidMarketOrders):
	"""A paid order is confirmed at placement, once, and its handlers wait for the commit."""

	def setUp(self):
		super().setUp()
		# A test rolls back to a savepoint, which keeps callbacks an earlier test queued.
		frappe.db.after_commit.reset()

	def test_a_paid_order_runs_handlers_after_its_commit(self, _get_hooks):
		confirmed.clear()

		sales_order = self.pay()

		self.assertEqual(get_pending_confirmations(), [sales_order.name])
		self.assertEqual(confirmed, [])

	def test_a_refused_payment_confirms_nothing(self, _get_hooks):
		quotation = frappe.get_doc("Quotation", self.quotation.name)
		with self.assertRaises(frappe.ValidationError):
			self.pay_amount(quotation, 1)

		self.assertEqual(get_pending_confirmations(), [])

	def pay_amount(self, quotation, amount):
		from commera.doc_events.payment_request import on_payment_request_update

		on_payment_request_update(self.make_payment_request(quotation, amount))


# The inherited cases already run in their own module.
for _name in [name for name in vars(test_market_orders.TestPaidMarketOrders) if name.startswith("test_")]:
	setattr(TestPaidOrderConfirmation, _name, None)


@patch("commera.orders.confirmation.get_handlers", return_value=[HANDLER])
class TestCodOrderConfirmation(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.after_commit.reset()

	def test_a_cod_order_is_confirmed_when_the_merchant_confirms_it(self, _get_hooks):
		sales_order = make_cod_order(submit=False)
		self.assertEqual(get_pending_confirmations(), [])

		confirm_order(sales_order.name)

		self.assertEqual(get_pending_confirmations(), [sales_order.name])

	def test_an_order_from_another_channel_is_not_a_store_confirmation(self, _get_hooks):
		on_sales_order_submit(frappe._dict(order_type="Sales", name="SO-X"))
		self.assertEqual(get_pending_confirmations(), [])

	def test_a_failing_handler_is_logged_and_does_not_raise(self, _get_hooks):
		with patch("commera.orders.confirmation.frappe.log_error") as log_error:
			run_handler("commera.tests.test_checkout_tax_summary.missing_handler", "SO-X")

		log_error.assert_called_once()
