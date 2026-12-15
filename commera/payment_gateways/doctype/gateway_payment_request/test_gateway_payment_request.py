# Copyright (c) 2026, company@bwhstudios.com and Contributors

from urllib.parse import parse_qs, urlparse

import frappe
from bwh_payments_core import testing
from bwh_payments_core.connectors.mpesa.stub import StubMpesaClient, build_stk_callback
from bwh_payments_core.connectors.razorpay.stub import StubRazorpayClient
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from bwh_payments_core.engine.payment_request import refund_on_payment_entry
from frappe.tests import IntegrationTestCase
from frappe.utils import set_request
from frappe.utils.data import flt

from commera.payment_gateways import api
from commera.payment_gateways.doctype.gateway_payment_request.gateway_payment_request import RETURN_ENDPOINT

GATEWAY = "Stripe Test Gateway"
WEBHOOK_SECRET = "whsec_test_secret"
IGNORE_TEST_RECORD_DEPENDENCIES = ["Address", "Company", "Customer", "Payment Request"]


def configure_stripe_gateway():
	settings = frappe.get_single("Stripe Gateway Settings")
	settings.update(
		{
			"enabled": 1,
			"mode": "Test",
			"public_key": "pk_test_x",
			"private_key": "sk_test_x",
			"webhook_secret": WEBHOOK_SECRET,
			"success_url": "https://shop.test/en/account/orders/confirmation",
			"failure_url": "https://shop.test/en/cart/checkout",
		}
	)
	settings.save(ignore_permissions=True)

	if not frappe.db.exists("Payment Gateway Profile", GATEWAY):
		frappe.get_doc(
			{
				"doctype": "Payment Gateway Profile",
				"name": GATEWAY,
				"gateway_settings": "Stripe Gateway Settings",
				"enabled": 1,
			}
		).insert(ignore_permissions=True)


def remove_stripe_gateway():
	requests = frappe.get_all("Gateway Payment Request", filters={"gateway": GATEWAY}, pluck="name")
	if requests:
		frappe.db.delete("Gateway Refund", {"payment_request": ["in", requests]})
		frappe.db.delete("Gateway Payment Request", {"name": ["in", requests]})
	frappe.db.delete("Integration Request", {"integration_request_service": ["like", f"{GATEWAY} %"]})
	frappe.delete_doc(
		"Payment Gateway Profile", GATEWAY, ignore_missing=True, ignore_permissions=True, force=True
	)
	frappe.db.set_single_value(
		"Stripe Gateway Settings",
		{"enabled": 0, "public_key": "", "private_key": "", "webhook_secret": ""},
	)


class TestGatewayPaymentRequest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.reference = frappe.get_doc({"doctype": "ToDo", "description": "payment engine test"}).insert()
		cls.gateway = testing.configure_test_gateway()

	def setUp(self):
		testing.reset()
		StubStripeClient.reset()

	def make_request(self, amount: float = 1000, **values):
		return frappe.get_doc(
			{
				"doctype": "Gateway Payment Request",
				"gateway": self.gateway,
				"amount": amount,
				"currency_code": "INR",
				"ref_doctype": "ToDo",
				"ref_docname": self.reference.name,
				**values,
			}
		).insert(ignore_permissions=True)

	def make_paid_request(self, amount: float = 1000):
		payment_request = self.make_request(amount)
		testing.pay(payment_request.name)
		payment_request.reload()
		return payment_request

	def get_refunds(self, payment_request) -> list:
		return frappe.get_all(
			"Gateway Refund",
			filters={"payment_request": payment_request.name},
			fields=["amount", "status", "refund_id", "payment_entry"],
			order_by="creation asc",
		)

	def test_inserting_a_request_opens_a_gateway_session(self):
		payment_request = self.make_request()

		self.assertEqual(payment_request.status, "Pending")
		self.assertTrue(payment_request.order_ref)
		self.assertTrue(payment_request.order_url)

	def test_paying_settles_the_request_once(self):
		payment_request = self.make_paid_request()
		self.assertEqual(payment_request.status, "Paid")
		self.assertTrue(payment_request.gateway_transaction_ref)

		modified = payment_request.modified
		payment_request.sync_status()
		payment_request.reload()
		self.assertEqual(payment_request.status, "Paid")
		self.assertEqual(payment_request.modified, modified, "a settled request never asks the gateway again")

	def test_a_partial_then_full_refund_fills_the_ledger(self):
		payment_request = self.make_paid_request(1000)

		with testing.without_commits():
			payment_request.refund(400)
			payment_request.reload()
			self.assertEqual(payment_request.status, "Partially Refunded")
			self.assertEqual(flt(payment_request.refund_amount), 400)

			payment_request.refund()
			payment_request.reload()

		self.assertEqual(payment_request.status, "Refunded")
		self.assertEqual(flt(payment_request.refund_amount), 1000)
		self.assertEqual(
			[(flt(row.amount), row.status) for row in self.get_refunds(payment_request)],
			[(400, "Processed"), (600, "Processed")],
		)

	def test_a_refund_cannot_exceed_what_is_left(self):
		payment_request = self.make_paid_request(1000)

		with testing.without_commits():
			payment_request.refund(700)
			payment_request.reload()
			with self.assertRaises(frappe.ValidationError):
				payment_request.refund(400)

		self.assertEqual(len(self.get_refunds(payment_request)), 1)

	def test_a_refused_refund_is_recorded_as_failed(self):
		payment_request = self.make_paid_request(1000)
		testing.set_next_refund_status("Failed")

		with testing.without_commits():
			with self.assertRaises(frappe.ValidationError):
				payment_request.refund(100)
			payment_request.reload()

		self.assertEqual([row.status for row in self.get_refunds(payment_request)], ["Failed"])
		self.assertEqual(flt(payment_request.refund_amount), 0)
		self.assertEqual(payment_request.status, "Paid")

	def test_a_pending_refund_settles_from_its_webhook_and_a_replay_changes_nothing(self):
		payment_request = self.make_paid_request(1000)
		testing.set_next_refund_status("Pending")

		with testing.without_commits():
			payment_request.refund(250)
			refund = frappe.get_all(
				"Gateway Refund", {"payment_request": payment_request.name}, pluck="name"
			)[0]
			payment_request.reload()
			self.assertEqual(flt(payment_request.refund_amount), 0, "a pending refund is not money back yet")

			testing.send_refund_webhook(refund, "Processed")
			testing.send_refund_webhook(refund, "Processed")
			payment_request.reload()

		self.assertEqual(flt(payment_request.refund_amount), 250)
		self.assertEqual(payment_request.status, "Partially Refunded")

	def test_a_refund_raised_in_the_gateway_dashboard_is_recorded(self):
		payment_request = self.make_paid_request(1000)

		with testing.without_commits():
			refund_id = testing.send_external_refund_webhook(payment_request.name, 300)
			payment_request.reload()

		self.assertEqual(
			[(row.refund_id, flt(row.amount)) for row in self.get_refunds(payment_request)],
			[(refund_id, 300)],
		)
		self.assertEqual(flt(payment_request.refund_amount), 300)

	def test_a_payment_entry_refunds_its_gateway_once(self):
		payment_request = self.make_paid_request(1000)
		payment_entry = frappe._dict(
			name="ACC-PAY-TEST-0001",
			payment_type="Pay",
			reference_no=payment_request.order_ref,
			mode_of_payment=self.gateway,
			paid_amount=200,
		)

		with testing.without_commits():
			refund_on_payment_entry(payment_entry)
			refund_on_payment_entry(payment_entry)

		self.assertEqual(
			[(flt(row.amount), row.payment_entry) for row in self.get_refunds(payment_request)],
			[(200, "ACC-PAY-TEST-0001")],
		)

	def test_a_payment_entry_for_another_mode_of_payment_is_left_alone(self):
		payment_request = self.make_paid_request(1000)

		refund_on_payment_entry(
			frappe._dict(
				name="ACC-PAY-TEST-0002",
				payment_type="Pay",
				reference_no=payment_request.order_ref,
				mode_of_payment="Cash",
				paid_amount=200,
			)
		)

		self.assertEqual(self.get_refunds(payment_request), [])

	def test_the_return_endpoint_confirms_with_the_gateway_and_redirects(self):
		payment_request = self.make_request(redirect_to="/orders/1")
		self.assertEqual(payment_request.return_endpoint, RETURN_ENDPOINT)

		StubRazorpayClient.pay(payment_request.order_ref)
		frappe.local.response = frappe._dict()
		api.return_from_gateway(payment_request.name)

		self.assertEqual(frappe.local.response.location, "/orders/1")
		self.assertEqual(
			frappe.db.get_value("Gateway Payment Request", payment_request.name, "status"), "Paid"
		)

	def test_the_old_bwh_payments_webhook_url_routes_to_commera(self):
		self.assertEqual(
			frappe.get_hooks("override_whitelisted_methods")["bwh_payments.bwh_payments.webhook.handle"][-1],
			"commera.payment_gateways.api.handle_webhook",
		)


class TestMpesaPaymentRequest(IntegrationTestCase):
	"""Real-DB M-Pesa STK Push flow through Gateway Payment Request and Commera's webhook endpoint."""

	def setUp(self):
		StubMpesaClient.reset()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.clear_document_cache, "Mpesa Gateway Settings", "Mpesa Gateway Settings")
		self.configure_mpesa()

	def configure_mpesa(self):
		settings = frappe.get_single("Mpesa Gateway Settings")
		settings.update(
			{
				"enabled": 1,
				"consumer_key": "zz_mpesa_key",
				"consumer_secret": "zz_mpesa_secret",
				"online_passkey": "zz_mpesa_passkey",
				"business_shortcode": "174379",
				"transaction_type": "Pay Bill",
				"test_mode": 1,
				"webhook_secret": "zz_mpesa_webhook_secret",
				"callback_url": "https://shop.test/api/method/commera.payment_gateways.api.handle_webhook?gateway=M-Pesa",
				"success_url": "https://shop.test/account/orders/confirmation",
			}
		)
		settings.save(ignore_permissions=True)
		if not frappe.db.exists("Payment Gateway Profile", "M-Pesa"):
			frappe.get_doc(
				{
					"doctype": "Payment Gateway Profile",
					"name": "M-Pesa",
					"gateway_settings": "Mpesa Gateway Settings",
					"enabled": 1,
				}
			).insert(ignore_permissions=True)
		else:
			frappe.db.set_value("Payment Gateway Profile", "M-Pesa", "enabled", 1)

	def make_mpesa_request(self, amount: float = 500, phone: str = "0712345678"):
		return frappe.get_doc(
			{
				"doctype": "Gateway Payment Request",
				"gateway": "M-Pesa",
				"amount": amount,
				"currency_code": "KES",
				"ref_doctype": "User",
				"ref_docname": "Administrator",
				"customer_phone": phone,
			}
		).insert(ignore_permissions=True)

	def test_stk_push_callback_marks_request_paid_and_records_mpesa_receipt(self):
		payment_request = self.make_mpesa_request(amount=1200)
		self.assertEqual(payment_request.status, "Pending")
		self.assertTrue(payment_request.order_ref.startswith("ws_CO_"))
		self.assertIn(f"reference_id={payment_request.name}", payment_request.order_url)

		StubMpesaClient.pay(payment_request.order_ref)
		callback_url = StubMpesaClient.created_requests[-1]["CallBackURL"]
		query = {key: values[0] for key, values in parse_qs(urlparse(callback_url).query).items()}
		payload = build_stk_callback(
			payment_request.order_ref, result_code=0, amount=1200, receipt_number="QGR7OWQX0R"
		)

		set_request(method="POST", query_string=query, data=payload)
		self.addCleanup(delattr, frappe.local, "request")
		with testing.without_commits():
			response = api.handle_webhook()

		self.assertEqual(response, {"status": "ok"})
		payment_request.reload()
		self.assertEqual(payment_request.status, "Paid")
		self.assertEqual(payment_request.gateway_transaction_ref, "QGR7OWQX0R")

	def test_signed_callback_cannot_settle_unpaid_mpesa_request(self):
		payment_request = self.make_mpesa_request(amount=1200)
		callback_url = StubMpesaClient.created_requests[-1]["CallBackURL"]
		query = {key: values[0] for key, values in parse_qs(urlparse(callback_url).query).items()}
		payload = build_stk_callback(
			payment_request.order_ref, result_code=0, amount=1200, receipt_number="SPOOFED123"
		)

		set_request(method="POST", query_string=query, data=payload)
		self.addCleanup(delattr, frappe.local, "request")
		with testing.without_commits():
			api.handle_webhook()

		payment_request.reload()
		self.assertEqual(payment_request.status, "Pending")
		self.assertFalse(payment_request.gateway_transaction_ref)

	def test_forged_mpesa_callback_is_rejected_without_changing_status(self):
		payment_request = self.make_mpesa_request(amount=500)
		payload = build_stk_callback(payment_request.order_ref, result_code=0, amount=500)

		set_request(
			method="POST",
			query_string={"gateway": "M-Pesa", "reference": payment_request.name, "token": "forged"},
			data=payload,
		)
		self.addCleanup(delattr, frappe.local, "request")
		frappe.local.response = frappe._dict()
		with testing.without_commits():
			api.handle_webhook()

		self.assertEqual(frappe.local.response.get("http_status_code"), 400)
		payment_request.reload()
		self.assertEqual(payment_request.status, "Pending")

	def test_callback_token_for_another_request_is_rejected_and_does_not_poison_settlement(self):
		self.make_mpesa_request(amount=500)
		first_callback = StubMpesaClient.created_requests[-1]["CallBackURL"]
		first_query = {key: values[0] for key, values in parse_qs(urlparse(first_callback).query).items()}

		second_request = self.make_mpesa_request(amount=900)
		second_callback = StubMpesaClient.created_requests[-1]["CallBackURL"]
		second_query = {key: values[0] for key, values in parse_qs(urlparse(second_callback).query).items()}
		payload = build_stk_callback(
			second_request.order_ref, result_code=0, amount=900, receipt_number="QGR9999999"
		)

		set_request(method="POST", query_string=first_query, data=payload)
		self.addCleanup(delattr, frappe.local, "request")
		frappe.local.response = frappe._dict()
		with testing.without_commits():
			api.handle_webhook()

		self.assertEqual(frappe.local.response.get("http_status_code"), 400)
		second_request.reload()
		self.assertEqual(second_request.status, "Pending")

		# Now Daraja settles the real payment: the rejected cross-request attempt must not block it.
		StubMpesaClient.pay(second_request.order_ref)
		set_request(method="POST", query_string=second_query, data=payload)
		with testing.without_commits():
			response = api.handle_webhook()

		self.assertEqual(response, {"status": "ok"})
		second_request.reload()
		self.assertEqual(second_request.status, "Paid")
		self.assertEqual(second_request.gateway_transaction_ref, "QGR9999999")

	def test_sync_status_confirms_payment_via_stk_push_query(self):
		payment_request = self.make_mpesa_request(amount=750)
		payment_request.sync_status()
		self.assertEqual(payment_request.status, "Pending")

		StubMpesaClient.pay(payment_request.order_ref)
		payment_request.sync_status()
		self.assertEqual(payment_request.status, "Paid")

	def test_sync_status_maps_cancelled_and_expired_stk_requests(self):
		cancelled = self.make_mpesa_request(amount=300)
		StubMpesaClient.cancel(cancelled.order_ref)
		cancelled.sync_status()
		self.assertEqual(cancelled.status, "Cancelled")

		expired = self.make_mpesa_request(amount=400)
		StubMpesaClient.expire(expired.order_ref)
		expired.sync_status()
		self.assertEqual(expired.status, "Expired")

	def test_manual_mpesa_refund_payment_entry_does_not_fail_on_submit(self):
		from commera.doc_events.payment_entry import on_submit

		payment_request = self.make_mpesa_request(amount=600)
		StubMpesaClient.pay(payment_request.order_ref)
		payment_request.sync_status()

		payment_entry = frappe._dict(
			name="ACC-PAY-MPESA-0001",
			payment_type="Pay",
			reference_no=payment_request.order_ref,
			mode_of_payment="M-Pesa",
			paid_amount=600,
			references=[],
		)
		on_submit(payment_entry)
		self.assertEqual(
			frappe.get_all("Gateway Refund", filters={"payment_request": payment_request.name}),
			[],
		)

	def test_mpesa_checkout_rejects_fractional_kes_and_rate_limits_phone(self):
		from commera.api.payments import (
			MPESA_STK_RATE_LIMIT,
			enforce_mpesa_phone_rate_limit,
			validate_mpesa_checkout,
		)

		quotation = frappe._dict(name="SAL-QTN-MPESA-TEST", currency="KES")
		with self.assertRaises(frappe.ValidationError):
			validate_mpesa_checkout(quotation, "M-Pesa", 100.5, {"customer_phone": "0712345678"})

		limit_key = "commera:mpesa_stk_limit:254799001122"
		frappe.cache.delete_value(limit_key)
		self.addCleanup(frappe.cache.delete_value, limit_key)

		for phone_variant in ("0799001122", "+254799001122", "254799001122", "799001122", "0799 001 122")[
			:MPESA_STK_RATE_LIMIT
		]:
			enforce_mpesa_phone_rate_limit(phone_variant)

		with self.assertRaises(frappe.ValidationError):
			enforce_mpesa_phone_rate_limit("0799001122")

	def test_saved_address_idor_is_blocked_and_billing_phone_beats_contact_phone(self):
		from commera.api.payments import get_gateway_customer, validate_saved_addresses_belong_to_party

		owner_customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": "Mpesa Owner Customer"}
		).insert(ignore_permissions=True)
		victim_customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": "Mpesa Victim Customer"}
		).insert(ignore_permissions=True)
		owner_contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "Mpesa",
				"last_name": "Owner",
				"email_ids": [{"email_id": "mpesa-owner@example.com", "is_primary": 1}],
				"phone_nos": [{"phone": "+14155550100"}],
			}
		).insert(ignore_permissions=True)
		owner_address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "Owner Nairobi",
				"address_line1": "Kenyatta Ave",
				"city": "Nairobi",
				"country": "Kenya",
				"phone": "0712345678",
				"links": [{"link_doctype": "Customer", "link_name": owner_customer.name}],
			}
		).insert(ignore_permissions=True)
		victim_address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "Victim Nairobi",
				"address_line1": "Moi Ave",
				"city": "Nairobi",
				"country": "Kenya",
				"phone": "0700999888",
				"links": [{"link_doctype": "Customer", "link_name": victim_customer.name}],
			}
		).insert(ignore_permissions=True)

		quotation = frappe._dict(
			party_name=owner_customer.name,
			contact_person=owner_contact.name,
			customer_address=owner_address.name,
			custom_guest_cart_key=None,
			contact_mobile=None,
		)
		self.assertEqual(get_gateway_customer(quotation)["customer_phone"], "0712345678")

		with self.assertRaises(frappe.PermissionError):
			validate_saved_addresses_belong_to_party(
				quotation,
				{
					"shipping_same_as_billing": True,
					"billing_address": {"is_saved": True, "address_id": victim_address.name},
				},
			)

		# Defense in depth: an address not linked to party_name is ignored even if attached directly.
		quotation.customer_address = victim_address.name
		self.assertEqual(get_gateway_customer(quotation)["customer_phone"], "+14155550100")
