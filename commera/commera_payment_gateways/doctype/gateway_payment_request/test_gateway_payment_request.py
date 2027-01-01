# Copyright (c) 2026, company@bwhstudios.com and Contributors

from email import message_from_string
from email.header import decode_header, make_header
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import frappe
from bwh_payments_core import testing
from bwh_payments_core.connectors import GatewayUnavailableError
from bwh_payments_core.connectors.mpesa.stub import StubMpesaClient, build_stk_callback
from bwh_payments_core.connectors.razorpay.stub import StubRazorpayClient
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from bwh_payments_core.engine.payment_request import refund_on_payment_entry
from frappe.handler import run_doc_method
from frappe.permissions import setup_custom_perms
from frappe.tests import IntegrationTestCase
from frappe.utils import set_request
from frappe.utils.data import add_to_date, flt, now_datetime

from commera.checkout.jobs import sync_pending_gateway_payments
from commera.commera_payment_gateways import api
from commera.commera_payment_gateways.doctype.gateway_payment_request.gateway_payment_request import (
	RETURN_ENDPOINT,
)
from commera.platform.roles import COMMERA_ADMIN
from commera.tests.test_admin_orders import make_test_sales_order
from commera.tests.test_order_access import make_staff_user

GATEWAY = "Stripe Test Gateway"
WEBHOOK_SECRET = "whsec_test_secret"
IGNORE_TEST_RECORD_DEPENDENCIES = ["Address", "Company", "Customer", "Payment Entry", "Payment Request"]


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

			with self.assertRaisesRegex(frappe.ValidationError, "exceeds the remaining refundable amount"):
				payment_request.refund(751)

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


class TestGatewayRecordAccess(IntegrationTestCase):
	"""The gateway owns these records. Accounting staff read them, and refund with a Payment Entry."""

	make_request = TestGatewayPaymentRequest.make_request
	make_paid_request = TestGatewayPaymentRequest.make_paid_request

	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		testing.reset()
		self.gateway = testing.configure_test_gateway()
		self.reference = frappe.get_doc({"doctype": "ToDo", "description": "payment access test"}).insert()
		self.accountant = make_staff_user("Accounts User")

	def make_pending_refund(self, payment_request) -> str:
		testing.set_next_refund_status("Pending")
		with testing.without_commits():
			payment_request.refund(250)
		return frappe.db.get_value("Gateway Refund", {"payment_request": payment_request.name})

	def give_accountants_every_right(self):
		"""A site that customised these rights keeps its own rows, which the doctype JSON no longer changes."""
		rights = dict.fromkeys(("read", "write", "create", "delete", "share"), 1)
		for doctype in ("Gateway Payment Request", "Gateway Refund"):
			setup_custom_perms(doctype)
			rule = {"parent": doctype, "role": "Accounts User", "permlevel": 0}
			frappe.db.set_value("Custom DocPerm", rule, rights)
			frappe.clear_cache(doctype=doctype)
			self.addCleanup(frappe.clear_cache, doctype=doctype)

	def check_accountant_cannot_change_gateway_records(self):
		payment_request = self.make_paid_request(1000)
		refund = self.make_pending_refund(payment_request)
		other_document = frappe.get_doc({"doctype": "ToDo", "description": "another order"}).insert().name
		frappe.set_user(self.accountant)

		for doctype, name, values in (
			("Gateway Payment Request", payment_request.name, {"status": "Refunded"}),
			("Gateway Payment Request", payment_request.name, {"ref_docname": other_document}),
			("Gateway Refund", refund, {"status": "Failed"}),
		):
			with self.subTest(doctype=doctype, values=values):
				doc = frappe.get_doc(doctype, name)
				doc.update(values)
				self.assertRaises(frappe.PermissionError, doc.save)
		with self.subTest("create"), self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				{"doctype": "Gateway Refund", "payment_request": payment_request.name, "amount": 10}
			).insert()
		with self.subTest("delete"), self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Gateway Refund", refund)

	def test_accounting_staff_cannot_change_a_payment_request_or_a_refund(self):
		self.check_accountant_cannot_change_gateway_records()

	def test_rights_a_site_customised_earlier_do_not_open_gateway_records(self):
		self.give_accountants_every_right()

		self.check_accountant_cannot_change_gateway_records()

	def test_accounting_staff_still_read_sync_and_refund(self):
		payment_request = self.make_paid_request(1000)
		refund = self.make_pending_refund(payment_request)
		testing.set_refund_status(refund, "Processed")
		frappe.set_user(self.accountant)

		self.assertTrue(frappe.get_list("Gateway Refund", {"payment_request": payment_request.name}))
		run_doc_method("sync_status", dt="Gateway Payment Request", dn=payment_request.name)
		run_doc_method("sync_refunds", dt="Gateway Payment Request", dn=payment_request.name)
		self.assertEqual(frappe.db.get_value("Gateway Refund", refund, "status"), "Processed")

		testing.set_next_refund_status("Processed")
		with testing.without_commits():
			refund_on_payment_entry(
				frappe._dict(
					name="ACC-PAY-TEST-0003",
					payment_type="Pay",
					reference_no=payment_request.order_ref,
					mode_of_payment=self.gateway,
					paid_amount=200,
				)
			)
		payment_request.reload()
		self.assertEqual(flt(payment_request.refund_amount), 450)

	def test_a_sync_asks_about_the_saved_payment_not_the_values_sent_with_it(self):
		paid_request = self.make_paid_request(1000)
		unpaid_request = self.make_request(1000)
		frappe.set_user(self.accountant)
		sent = frappe.get_doc("Gateway Payment Request", unpaid_request.name).as_dict()
		sent.order_ref = paid_request.order_ref

		run_doc_method("sync_status", docs=frappe.as_json(sent))

		self.assertEqual(
			frappe.db.get_value("Gateway Payment Request", unpaid_request.name, "status"), "Pending"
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
				"callback_url": "https://shop.test/api/method/commera.commera_payment_gateways.api.handle_webhook?gateway=M-Pesa",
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
		# Daraja's query does not confirm the payment, so the webhook job asks to run again later.
		with testing.without_commits(), self.assertRaises(frappe.RetryBackgroundJobError):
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
		self.assertEqual(cancelled.status_reason_code, "cancelled_by_user")

		expired = self.make_mpesa_request(amount=400)
		StubMpesaClient.expire(expired.order_ref)
		expired.sync_status()
		self.assertEqual(expired.status, "Expired")
		self.assertEqual(
			frappe.db.get_value(
				"Gateway Payment Request", expired.name, ["status_reason_code", "status_reason"]
			),
			("phone_unreachable", "DS timeout user cannot be reached"),
		)

	def test_failed_queries_store_their_reasons(self):
		for result_code, reason_code in (("2001", "wrong_pin"), ("1", "insufficient_funds")):
			with self.subTest(result_code=result_code):
				payment_request = self.make_mpesa_request(amount=300)
				StubMpesaClient.fail(payment_request.order_ref, result_code)
				payment_request.sync_status()
				self.assertEqual(
					(payment_request.status, payment_request.status_reason_code), ("Not Paid", reason_code)
				)

	def test_each_failure_reason_has_its_own_copy_and_only_no_debit_reasons_promise_it(self):
		from commera.commera_payment_gateways.shopper_payment import get_payment_failure_copy

		phone, amount = "0712 345 678", "KSh\u00a0500"
		# The number stays in order inside Arabic copy.
		isolated_phone = f"\u2066{phone}\u2069"
		cases = {
			"phone_unreachable": f"The prompt did not reach {isolated_phone}.",
			"expired": f"The prompt on {isolated_phone} expired",
			"insufficient_funds": f"too low to pay {amount}.",
			"subscriber_busy": f"Another M-Pesa payment is open on {isolated_phone}.",
			"daily_limit_exceeded": f"cannot take a payment of {amount}",
			"merchant_setup": "M-Pesa is not available for this store right now.",
			"declined": "M-Pesa did not complete the payment.",
			None: "M-Pesa did not complete the payment.",
		}
		for reason_code, expected in cases.items():
			with self.subTest(reason_code=reason_code):
				message, detail = get_payment_failure_copy(reason_code, phone, amount)
				self.assertIn(expected, message)
				no_debit = reason_code not in ("merchant_setup", "declined", None)
				self.assertEqual(detail.startswith("No money was taken."), no_debit)

	def test_a_failed_callback_applies_directly_with_its_reason(self):
		payment_request = self.make_mpesa_request(amount=300)
		self.send_callback(
			payment_request,
			build_stk_callback(
				payment_request.order_ref, result_code=1037, result_desc="DS timeout user cannot be reached"
			),
		)

		payment_request.reload()
		self.assertEqual(
			(payment_request.status, payment_request.status_reason_code), ("Expired", "phone_unreachable")
		)
		self.assertEqual(StubMpesaClient.queried_requests, [])

	def test_manual_mpesa_refund_payment_entry_does_not_fail_on_submit(self):
		from commera.commera_payment_gateways.payment_entry import on_submit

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
		from commera.checkout.gateways import (
			MPESA_STK_RATE_LIMIT,
			MpesaPromptLimitError,
			enforce_mpesa_phone_rate_limit,
			validate_mpesa_checkout,
		)

		quotation = frappe._dict(name="SAL-QTN-MPESA-TEST", currency="KES")
		with self.assertRaises(frappe.ValidationError):
			validate_mpesa_checkout(quotation, "M-Pesa", 100.5, {"customer_phone": "0712345678"})

		self.clear_prompt_limit("254712345678")
		# A number that is not a Kenyan mobile number never counts against anyone.
		with self.assertRaises(frappe.ValidationError):
			validate_mpesa_checkout(quotation, "M-Pesa", 100, {"customer_phone": "12345"})
		self.assertFalse(frappe.cache.exists("commera:mpesa_stk_limit:12345"))

		variants = ("0712345678", "+254 0712 345 678", "254712345678", "712345678", "0712 345 678")
		for phone_variant in variants[:MPESA_STK_RATE_LIMIT]:
			enforce_mpesa_phone_rate_limit(phone_variant)

		frappe.local.message_log = []
		with self.assertRaises(MpesaPromptLimitError) as raised:
			enforce_mpesa_phone_rate_limit("0712345678")
		self.assertEqual(
			str(raised.exception), "You can send a new prompt to \u20660712 345 678\u2069 in 10 minutes."
		)

	def clear_prompt_limit(self, msisdn: str):
		limit_key = frappe.cache.make_key(f"commera:mpesa_stk_limit:{msisdn}")
		frappe.cache.delete(limit_key)
		self.addCleanup(frappe.cache.delete, limit_key)

	def test_payment_phone_overrides_billing_phone_without_editing_address(self):
		from commera.checkout.gateways import get_gateway_customer, validate_mpesa_checkout

		self.clear_prompt_limit("254712345678")
		address = self.make_kenyan_address("0712345678")
		quotation = frappe._dict(
			name="SAL-QTN-MPESA-PHONE",
			currency="KES",
			party_name=address.links[0].link_name,
			customer_address=address.name,
			custom_guest_cart_key=None,
			contact_person=None,
			contact_mobile=None,
		)
		customer = get_gateway_customer(quotation)

		validate_mpesa_checkout(quotation, "M-Pesa", 500, customer, payment_phone="0712 345 678")
		payment_request = frappe.get_doc(
			{
				"doctype": "Gateway Payment Request",
				"gateway": "M-Pesa",
				"amount": 500,
				"currency_code": "KES",
				"ref_doctype": "User",
				"ref_docname": "Administrator",
				**customer,
			}
		).insert(ignore_permissions=True)

		push = StubMpesaClient.created_requests[-1]
		self.assertEqual((push["PartyA"], push["PhoneNumber"]), (254712345678, 254712345678))
		self.assertEqual(payment_request.customer_phone, "254712345678")
		self.assertEqual(frappe.db.get_value("Address", address.name, "phone"), "0712345678")

	def test_invalid_payment_phone_is_refused_before_daraja(self):
		from commera.checkout.gateways import validate_mpesa_checkout

		quotation = frappe._dict(name="SAL-QTN-MPESA-PHONE", currency="KES")
		for payment_phone, message in (
			("0723", "Enter a Kenyan mobile number, for example 0712 345 678."),
			(" ", "Enter your M-Pesa phone number."),
		):
			with (
				self.subTest(payment_phone=payment_phone),
				self.assertRaises(frappe.ValidationError) as raised,
			):
				validate_mpesa_checkout(quotation, "M-Pesa", 500, {"customer_phone": None}, payment_phone)
			self.assertEqual(str(raised.exception), message)
		self.assertEqual(StubMpesaClient.created_requests, [])

	def make_kenyan_address(self, phone: str):
		customer = frappe.get_doc({"doctype": "Customer", "customer_name": "ZZ Mpesa Phone Customer"}).insert(
			ignore_permissions=True
		)
		return frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "ZZ Mpesa Phone Nairobi",
				"address_line1": "Kenyatta Ave",
				"city": "Nairobi",
				"country": "Kenya",
				"phone": phone,
				"links": [{"link_doctype": "Customer", "link_name": customer.name}],
			}
		).insert(ignore_permissions=True)

	def send_callback(self, payment_request, payload: bytes):
		callback_url = next(
			push["CallBackURL"]
			for push in StubMpesaClient.created_requests
			if f"reference={payment_request.name}" in push["CallBackURL"]
		)
		query = {key: values[0] for key, values in parse_qs(urlparse(callback_url).query).items()}
		if not hasattr(frappe.local, "request"):
			self.addCleanup(delattr, frappe.local, "request")
		set_request(method="POST", query_string=query, data=payload)
		with testing.without_commits():
			return api.handle_webhook()

	def make_cart_request(self, phone: str = "254712345678"):
		"""A pending M-Pesa request on a cart Administrator owns, as checkout opens one."""
		sales_order = make_test_sales_order(submit=False)
		quotation = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": sales_order.customer,
				"company": sales_order.company,
				"currency": sales_order.currency,
				"conversion_rate": 1,
				"order_type": "Shopping Cart",
				"items": [{"item_code": sales_order.items[0].item_code, "qty": 1, "rate": 500}],
			}
		).insert(ignore_permissions=True)
		quotation.db_set("contact_email", frappe.db.get_value("User", "Administrator", "email"))
		payment_request = frappe.get_doc(
			{
				"doctype": "Gateway Payment Request",
				"gateway": "M-Pesa",
				"amount": 500,
				"currency_code": "KES",
				"ref_doctype": "Quotation",
				"ref_docname": quotation.name,
				"customer_phone": phone,
			}
		).insert(ignore_permissions=True)
		query_key = f"commera:mpesa_query:{payment_request.name}"
		self.addCleanup(frappe.cache.delete_value, query_key)
		return payment_request

	def test_a_brief_daraja_error_while_polling_keeps_the_page_pending(self):
		from commera.checkout.payments import resolve_checkout_payment

		payment_request = self.make_cart_request()

		def daraja_unavailable(client, payload):
			frappe.throw(frappe._("Safaricom did not answer"), exc=GatewayUnavailableError)

		frappe.local.message_log = []
		with patch.object(StubMpesaClient, "query_stk_push", daraja_unavailable):
			result = resolve_checkout_payment(payment_request.name)

		self.assertEqual(result["status"], "Pending")
		self.assertEqual(result["payment"]["phone"], "0712 345 678")
		self.assertEqual(frappe.local.message_log, [])

	def test_polling_asks_daraja_at_most_every_ten_seconds(self):
		from commera.checkout.payments import resolve_checkout_payment

		payment_request = self.make_cart_request()
		frappe.cache.delete_value(f"commera:mpesa_query:{payment_request.name}")

		resolve_checkout_payment(payment_request.name)
		resolve_checkout_payment(payment_request.name)

		self.assertEqual(len(StubMpesaClient.queried_requests), 1)

	def test_a_paid_callback_on_a_closed_request_notifies_the_store_owner_once(self):
		owner = self.make_store_owner()
		make_outgoing_email_account()
		payment_request = self.make_cart_request()
		StubMpesaClient.expire(payment_request.order_ref)
		payment_request.sync_status()
		self.assertEqual(payment_request.status, "Expired")

		StubMpesaClient.pay(payment_request.order_ref)
		payload = build_stk_callback(payment_request.order_ref, result_code=0, receipt_number="LATE7OWQX0")
		notice_failures = []
		log_error = frappe.log_error

		def record_notice_failure(*args, **kwargs):
			if kwargs.get("title", "").startswith("Could not notify"):
				notice_failures.append(frappe.get_traceback())
			return log_error(*args, **kwargs)

		with patch("commera.commera_payment_gateways.late_payments.frappe.log_error", record_notice_failure):
			self.send_callback(payment_request, payload)
		self.assertEqual(notice_failures, [])

		payment_request.reload()
		self.assertEqual(payment_request.status, "Expired")
		self.assertEqual(payment_request.gateway_transaction_ref, "LATE7OWQX0")
		error_title = f"M-Pesa payment received for a closed request {payment_request.name}"
		self.assertEqual(len(frappe.get_all("Error Log", {"method": error_title})), 1)
		self.assertEqual(self.get_webhook_status(payment_request), "Failed")

		quotation = payment_request.ref_docname
		notices = frappe.get_all(
			"Notification Log",
			filters={"for_user": owner, "document_type": "Quotation", "document_name": quotation},
			fields=["subject", "email_content"],
		)
		self.assertEqual(len(notices), 1)
		self.assertIn(quotation, notices[0].subject)
		self.assertIn("LATE7OWQX0", notices[0].email_content)
		self.assertIn("500", notices[0].email_content)
		emails = frappe.get_all(
			"Email Queue Recipient",
			filters={"recipient": owner, "parent": ("in", self.get_late_payment_emails(quotation))},
		)
		self.assertEqual(len(emails), 1)
		self.assertEqual(frappe.db.get_value("Quotation", quotation, "docstatus"), 0)

		# A redelivery without a receipt runs the hook again, but the owner hears about it once.
		frappe.get_doc("Quotation", quotation).run_method("on_late_payment", payment_request)
		self.assertEqual(
			frappe.db.count("Notification Log", {"for_user": owner, "document_name": quotation}), 1
		)
		self.assertEqual(len(self.get_late_payment_emails(quotation)), 1)

		# A second closed request on the same cart that is also paid late is a new notice.
		second_request = frappe._dict(
			name=f"{payment_request.name}-second",
			gateway="M-Pesa",
			amount=500,
			currency_code="KES",
			gateway_transaction_ref="LATE7OWQX1",
		)
		frappe.get_doc("Quotation", quotation).run_method("on_late_payment", second_request)
		self.assertEqual(
			frappe.db.count("Notification Log", {"for_user": owner, "document_name": quotation}), 2
		)

	def test_a_request_still_processing_after_fifteen_minutes_expires_and_the_sweep_finds_it_paid(self):
		owner = self.make_store_owner()
		payment_request = self.make_cart_request()
		frappe.db.set_value(
			"Gateway Payment Request",
			payment_request.name,
			"creation",
			add_to_date(now_datetime(), minutes=-20),
			update_modified=False,
		)
		StubMpesaClient.processing(payment_request.order_ref)
		payment_request.reload()
		payment_request.sync_status()
		self.assertEqual(
			(payment_request.status, payment_request.status_reason_code), ("Expired", "unconfirmed")
		)

		StubMpesaClient.pay(payment_request.order_ref)
		with patch.object(frappe.db, "commit"):
			sync_pending_gateway_payments()
			sync_pending_gateway_payments()

		payment_request.reload()
		self.assertEqual(
			(payment_request.status, payment_request.status_reason_code), ("Expired", "paid_late")
		)
		self.assertEqual(
			frappe.db.count(
				"Notification Log", {"for_user": owner, "document_name": payment_request.ref_docname}
			),
			1,
		)

	def make_store_owner(self) -> str:
		email = "zz-mpesa-store-owner@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": "ZZ Store Owner", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		frappe.get_doc("User", email).add_roles(COMMERA_ADMIN)
		return email

	def get_webhook_status(self, payment_request) -> str:
		return frappe.get_all(
			"Integration Request",
			filters={
				"reference_docname": payment_request.name,
				"integration_request_service": "M-Pesa Webhook",
			},
			pluck="status",
			order_by="creation desc",
			limit=1,
		)[0]

	def get_late_payment_emails(self, quotation: str) -> list[str]:
		# The subject header can fold across lines in the MIME text, so read it decoded.
		emails = frappe.get_all(
			"Email Queue",
			filters={"reference_doctype": "Quotation", "reference_name": quotation},
			fields=["name", "message"],
		)
		return [
			email.name
			for email in emails
			if "after the checkout closed" in " ".join(get_email_subject(email.message).split())
		]

	def test_a_callback_after_the_poll_settled_the_payment_still_stores_the_receipt(self):
		payment_request = self.make_mpesa_request(amount=700)
		StubMpesaClient.pay(payment_request.order_ref)
		payment_request.sync_status()
		self.assertEqual((payment_request.status, payment_request.gateway_transaction_ref), ("Paid", None))

		self.send_callback(
			payment_request,
			build_stk_callback(
				payment_request.order_ref, result_code=0, amount=700, receipt_number="SLK4H7ABCD"
			),
		)

		self.assertEqual(
			frappe.db.get_value("Gateway Payment Request", payment_request.name, "gateway_transaction_ref"),
			"SLK4H7ABCD",
		)

	def test_saved_address_idor_is_blocked_and_billing_phone_beats_contact_phone(self):
		from commera.checkout.addresses import validate_saved_addresses_belong_to_party
		from commera.checkout.gateways import get_gateway_customer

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


def get_email_subject(message: str) -> str:
	return str(make_header(decode_header(message_from_string(message)["Subject"])))


def make_outgoing_email_account():
	"""The late-payment email needs one; a CI site has none."""
	if frappe.db.exists("Email Account", {"default_outgoing": 1, "enable_outgoing": 1}):
		return
	frappe.get_doc(
		{
			"doctype": "Email Account",
			"email_account_name": "zz M-Pesa Test Outgoing",
			"email_id": "store@mpesa.commera.test",
			"smtp_server": "smtp.mpesa.invalid",
			"no_smtp_authentication": 1,
			"enable_outgoing": 1,
			"default_outgoing": 1,
		}
	).insert(ignore_permissions=True)
