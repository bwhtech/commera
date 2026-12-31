# Copyright (c) 2026, company@bwhstudios.com and Contributors

from unittest.mock import patch

import frappe
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from frappe.utils.data import add_days, cstr, flt, now_datetime, today

from commera.api.admin.customers import get_customer
from commera.api.admin.orders import MAX_PAGE_LENGTH, ORDER_TABS, fulfil_order, get_order, get_orders
from commera.emails.notifications import get_order_context, render_customer_email
from commera.gift_cards.accounting import TAX_EXEMPT_ACCOUNT_NAME
from commera.gift_cards.products import create_gift_card_product
from commera.orders.print_views import get_invoice_document, get_order_confirmation_view
from commera.orders.shopper_view.order_detail import build_order_detail_view
from commera.orders.shopper_view.order_list import build_order_list_view
from commera.orders.status import update_sales_order_ecommerce_status
from commera.tests import test_gift_cards_checkout_refunds as checkout_tests
from commera.tests import test_gift_cards_products_fulfillment as fulfillment_tests


class TestGiftCardOrderStatus(checkout_tests.GiftCardCheckoutBase):
	place_mixed_order = checkout_tests.TestGiftCardEmailsAndInvoicePrint.place_mixed_order
	refund = checkout_tests.TestGiftCardRefundSafety.refund
	make_cart_quotation = fulfillment_tests.TestGiftCardCheckoutShippingCodAndFulfillment.make_cart_quotation

	def setUp(self):
		super().setUp()
		frappe.set_user(self.admin_user)
		product = create_gift_card_product(
			title=f"ZZ Status GC {frappe.generate_hash(length=6)}", denominations=[100], publish=1
		)
		self.gift_card = product["variants"][0]["item_code"]
		frappe.set_user("Administrator")

	def place(self, *item_codes, **values):
		order, _payment_request = self.place_mixed_order(
			[{"item_code": item_code, "qty": 1, **values} for item_code in item_codes], shopper=self.shopper
		)
		return order

	def place_unpaid(self):
		from commera.platform.compat import _make_sales_order

		quotation = self.make_cart_quotation([{"item_code": self.gift_card}])
		quotation.submit()
		order = _make_sales_order(quotation.name, ignore_permissions=True)
		order.delivery_date = order.transaction_date
		order.custom_ecommerce_payment_mode = checkout_tests.TEST_GATEWAY
		order.insert(ignore_permissions=True)
		order.submit()
		return order

	def set_cards(self, order, **values):
		frappe.db.set_value("Commera Gift Card", {"sales_order": order.name}, values)

	def assert_owner_sees(self, order, tab: str, label: str):
		"""The list, its tabs, the order page, and the customer page must all say the same."""
		found = {}
		for name in ORDER_TABS:
			page = get_orders(status=name, search=order.name, page_length=MAX_PAGE_LENGTH)
			self.assertEqual(page["total"], len(page["orders"]))
			self.assertEqual(page["tab_counts"][name], len(page["orders"]))
			if page["orders"]:
				found[name] = page["orders"][0]
		self.assertEqual(list(found), [tab])
		detail = get_order(order.name)
		self.assertEqual(detail["state"]["label"], label)
		self.assertEqual(found[tab]["state"], detail["state"])
		rows = {row["name"]: row for row in get_customer(order.customer)["recent_orders"]}
		self.assertEqual(rows[order.name]["state"], detail["state"])
		return detail

	def read_shopper_page(self, order) -> tuple[dict, dict]:
		frappe.set_user(self.shopper)
		try:
			view = build_order_detail_view(order.name)
			rows = {cstr(row["name"]): row for row in build_order_list_view()["orders"]}
		finally:
			frappe.set_user("Administrator")
		return view, rows[order.name]

	def test_a_paid_gift_card_order_is_done_once_its_cards_are_issued(self):
		order = self.place(self.gift_card)
		detail = self.assert_owner_sees(order, "closed", "Issued")
		self.assertFalse(detail["needs_shipping"])
		self.assertFalse(detail["can_fulfil"])
		self.assertEqual(detail["unfulfilled_lines"], [])
		self.assertEqual(detail["progress"], [])

		self.set_cards(order, notification_sent_at=now_datetime(), notification_delivery_state="sent")
		self.assert_owner_sees(order, "closed", "Sent")
		view, row = self.read_shopper_page(order)
		self.assertEqual((view["badge"]["label"], view["hero_subline"]), ("Sent", "Sent by email"))
		self.assertEqual(view["stepper"], [])
		self.assertEqual(row["next_step"], "Sent by email")

	def test_a_card_whose_email_failed_says_so_to_the_owner(self):
		order = self.place(self.gift_card)
		self.set_cards(order, notification_delivery_state="failed")
		self.assert_owner_sees(order, "closed", "Not sent")

	def test_a_gift_card_bought_with_a_gift_card_is_done_too(self):
		self.enable_gift_cards(allow_gift_card_purchase_with_gift_card=1)
		_name, code = self.issue_card(100.0)
		order, payment_request = self.place_split_order(
			shopper=self.shopper, item_code=self.gift_card, gift_card_codes=[code]
		)
		self.assertIsNone(payment_request)
		self.assert_owner_sees(order, "closed", "Issued")

	def test_a_scheduled_card_says_scheduled_on_both_sides(self):
		order = self.place(
			self.gift_card,
			attributes={
				"send_to_recipient": "1",
				"recipient_email": "later@example.com",
				"send_on": cstr(add_days(today(), 20)),
			},
		)
		self.assert_owner_sees(order, "closed", "Scheduled")
		view, row = self.read_shopper_page(order)
		self.assertEqual(view["badge"]["label"], "Scheduled")
		self.assertIn("Sends on", view["hero_subline"])
		self.assertEqual(row["next_step"], view["hero_subline"])

	def test_an_unpaid_gift_card_order_waits_for_its_payment(self):
		order = self.place_unpaid()
		update_sales_order_ecommerce_status(order.name)
		self.assert_owner_sees(order, "unpaid", "Awaiting payment")

	def test_a_paid_order_whose_cards_were_not_issued_stays_visible(self):
		with patch("commera.gift_cards.fulfillment.fulfill_order_gift_cards", return_value=[]):
			order = self.place(self.gift_card)
		self.assert_owner_sees(order, "to_ship", "To send")

	def test_a_cancelled_gift_card_order_reads_as_cancelled(self):
		from commera.orders.refunds import cancel_shopper_order

		order = self.place(self.gift_card)
		frappe.set_user(self.shopper)
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=StubStripeClient(),
			),
			patch.object(frappe.db, "commit"),
		):
			cancel_shopper_order(order.name)
		frappe.set_user("Administrator")
		self.assert_owner_sees(order, "closed", "Cancelled")

	def test_a_cancelled_unpaid_order_says_nothing_about_a_shipment(self):
		order = self.place_unpaid()
		order.cancel()
		view = build_order_detail_view(order.name)
		self.assertEqual(view["badge"]["key"], "cancelled")
		self.assertNotIn("shipment", view["hero_subline"])

	def test_a_refunded_gift_card_order_stays_closed(self):
		order = self.place(self.gift_card)
		self.refund(order.name)
		self.assert_owner_sees(order, "closed", "Disabled")

	def test_a_refund_paid_as_a_new_card_is_not_the_card_that_was_bought(self):
		order = self.place(self.gift_card)
		self.set_cards(order, status="Disabled")
		self.issue_card(100.0, source="Refund", sales_order=order.name)
		self.assert_owner_sees(order, "closed", "Disabled")
		view, _row = self.read_shopper_page(order)
		self.assertEqual(view["badge"]["label"], "Disabled")

	def test_a_mixed_order_follows_the_shirt(self):
		make_stock_entry(
			item_code=self.item, to_warehouse=self.warehouse, qty=1, rate=50, company=self.company
		)
		order = self.place(self.item, self.gift_card)
		detail = self.assert_owner_sees(order, "to_ship", "To ship")
		self.assertTrue(detail["needs_shipping"])
		self.assertTrue(detail["can_fulfil"])
		self.assertEqual([line["item_code"] for line in detail["unfulfilled_lines"]], [self.item])

		delivery_note = fulfil_order(order.name)["delivery_note"]
		frappe.db.set_value("Delivery Note", delivery_note, "custom_fulfilment_status", "Fulfilled")
		update_sales_order_ecommerce_status(order.name)
		self.assert_owner_sees(order, "shipped", "Shipped")

		frappe.db.set_value("Delivery Note", delivery_note, "custom_fulfilment_status", "Delivered")
		update_sales_order_ecommerce_status(order.name)
		self.assert_owner_sees(order, "closed", "Delivered")

	def test_a_part_shipped_mixed_order_is_still_to_ship(self):
		order = self.place(self.item, self.gift_card)
		frappe.db.set_value(
			"Sales Order", order.name, {"per_delivered": 25, "custom_ecommerce_status": "Partially Shipped"}
		)
		self.assert_owner_sees(order, "to_ship", "Partly shipped")

	def test_a_gift_card_order_email_and_prints_bill_but_never_ship(self):
		order = self.place(self.gift_card)
		context = get_order_context(order)
		self.assertIsNone(context["order"]["shipping"])
		self.assertTrue(context["order"]["billing"]["lines"])
		self.assertNotIn("Shipping to", render_customer_email("order_confirmation", context)["html"])
		self.assertIsNone(get_order_confirmation_view(order)["doc"]["shipping"])

		invoice = frappe.get_doc(
			"Sales Invoice",
			frappe.db.get_value("Sales Invoice Item", {"sales_order": order.name, "docstatus": 1}, "parent"),
		)
		self.assertFalse(get_invoice_document(invoice)["needs_shipping"])
		self.assertNotIn(
			"Shipped to", frappe.get_print("Sales Invoice", invoice.name, "Commera Invoice", doc=invoice)
		)

		mixed = get_order_context(self.place(self.item, self.gift_card))["order"]
		self.assertTrue(mixed["shipping"]["lines"])

	def test_the_tax_exempt_account_is_not_shown_to_a_shopper(self):
		order = self.place(self.gift_card)
		company = order.company
		abbr = frappe.get_cached_value("Company", company, "abbr")
		template = {"charge_type": "On Net Total", "rate": 0, "tax_amount": 0, "base_tax_amount": 0}
		order.append("taxes", {**template, "account_head": f"{TAX_EXEMPT_ACCOUNT_NAME} - {abbr}"})
		order.append("taxes", {**template, "account_head": f"VAT 0% - {abbr}"})
		for row in order.taxes:
			row.description = row.description or row.account_head
			if row.is_new():
				row.db_insert()

		labels = [row["label"] for row in get_order_context(order)["order"]["totals"]["charges"]]
		self.assertEqual(labels, [f"VAT 0% - {abbr}"])
		view, _row = self.read_shopper_page(order)
		self.assertEqual([row["description"] for row in view["order"]["taxes"]], labels)
		self.assertEqual(flt(view["order"]["grand_total"]), 100.0)
