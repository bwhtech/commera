# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Pre-launch API hardening: POST-only writes, the private store's API gate, review PII, and cancel order.

import importlib
from unittest.mock import patch

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.handler import is_valid_http_method
from frappe.tests import IntegrationTestCase
from frappe.utils import set_request

from commera.api import orders, reviews, users, utils
from commera.api.admin import reviews as admin_reviews
from commera.orders.refunds import cancel_shopper_order
from commera.platform.roles import COMMERA_ADMIN
from commera.storefront.access import block_private_storefront_api
from commera.tests.test_admin_orders import make_test_sales_order
from commera.tests.test_order_access import make_website_user
from commera.tests.test_reviews import ReviewsTestCase

# `return` is a keyword, so commera.api.return can only be reached by string path.
return_api = importlib.import_module("commera.api.return")

STORE_ADMIN = "api-hardening-admin@example.com"
SHOPPER = "api-hardening-shopper@example.com"


def use_request(test: IntegrationTestCase, method: str, path: str):
	"""A request on frappe.local for this test only: a leftover one turns on rate limits elsewhere."""
	test.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
	test.addCleanup(setattr, frappe.local, "form_dict", frappe.local.form_dict)
	set_request(method=method, path=path)
	frappe.local.form_dict = frappe._dict()


class TestWritesArePostOnly(IntegrationTestCase):
	ENDPOINTS = (
		orders.cancel_order,
		return_api.return_items,
		users.delete_user_address,
		utils.notify_user_product,
		reviews.submit_review,
		reviews.update_review,
		admin_reviews.set_published,
		admin_reviews.save_reply,
	)

	def test_a_get_request_is_refused_and_a_post_is_allowed(self):
		for endpoint in self.ENDPOINTS:
			with self.subTest(endpoint=endpoint.__qualname__):
				use_request(self, "GET", "/api/v2/method/" + endpoint.__module__)
				self.assertRaises(frappe.PermissionError, is_valid_http_method, endpoint)
				use_request(self, "POST", "/api/v2/method/" + endpoint.__module__)
				is_valid_http_method(endpoint)

	def test_the_transaction_list_wrapper_is_gone(self):
		self.assertFalse(hasattr(utils, "get_whitelist_transaction_list"))


class TestPrivateStorefrontApiGate(IntegrationTestCase):
	BLOCKED = (
		"commera.api.storefront.shop.get_shop",
		"commera.api.storefront.cart.get_cart",
		"commera.api.cart.get_detail_for_cart_items",
		"commera.api.search.typeahead",
		"commera.api.server_cart.get_server_cart",
		"commera.api.payments.initiate_checkout_with_mode",
		"commera.api.checkout.apply_shipping_rule",
		"commera.api.shipping.get_shipping_options",
		"commera.api.signup.send_signup_otp",
		"commera.api.reviews.get_reviews",
		"commera.api.utils.notify_user_product",
		"commera.api.utils.get_search_results",
	)
	OPEN = (
		"commera.api.admin.home.get_home",
		"commera.shipping.webhook.handle",
		"bwh_payments_core.api.webhook",
		"commera.commera_payment_gateways.api.handle_webhook",
		"commera.commera_payment_gateways.api.return_from_gateway",
		"commera.api.storefront.auth.log_in",
		"commera.api.signup.verify_login_otp",
		"commera.api.payments.confirm_payment",
		"login",
		"frappe.auth.get_logged_user",
	)

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		# A Single's cached copy outlives the rollback unless it is cleared too.
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(frappe.db.rollback)
		create_user(STORE_ADMIN, COMMERA_ADMIN)
		create_user(SHOPPER, "Customer")
		frappe.db.set_value("User", SHOPPER, "user_type", "Website User")

	def call(self, user: str, method: str):
		frappe.set_user(user)
		use_request(self, "POST", f"/api/v2/method/{method}")
		block_private_storefront_api()

	def set_published(self, published: int):
		frappe.db.set_single_value("Commera Settings", "storefront_published", published)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def test_a_private_store_refuses_visitors_its_storefront_apis(self):
		self.set_published(0)
		for user in ("Guest", SHOPPER):
			for method in self.BLOCKED:
				with self.subTest(user=user, method=method):
					self.assertRaises(frappe.PermissionError, self.call, user, method)

	def test_the_cmd_parameter_is_gated_like_the_path(self):
		self.set_published(0)
		frappe.set_user("Guest")
		use_request(self, "POST", "/")
		frappe.local.form_dict = frappe._dict(cmd="commera.api.search.typeahead")
		self.assertRaises(frappe.PermissionError, block_private_storefront_api)

	def test_staff_preview_a_private_store_through_its_apis(self):
		self.set_published(0)
		for method in self.BLOCKED:
			with self.subTest(method=method):
				self.call(STORE_ADMIN, method)

	def test_admin_webhook_and_login_apis_stay_open_on_a_private_store(self):
		self.set_published(0)
		for method in self.OPEN:
			with self.subTest(method=method):
				self.call("Guest", method)

	def test_a_published_store_answers_visitors(self):
		self.set_published(1)
		for method in self.BLOCKED:
			with self.subTest(method=method):
				self.call("Guest", method)

	def test_the_gate_runs_as_an_auth_hook(self):
		self.assertIn(
			"commera.storefront.access.block_private_storefront_api", frappe.get_hooks("auth_hooks")
		)


class TestGuestReviewsHideUsers(ReviewsTestCase):
	def test_a_guest_never_sees_a_reviewer_or_replier_email(self):
		name = self.make_review(published=True)
		frappe.db.set_value("User", self.shopper, "full_name", "")
		frappe.db.set_value(
			"Product Review",
			name,
			{"seller_reply": "Thanks!", "replied_by": "Administrator", "replied_on": frappe.utils.now()},
		)

		frappe.set_user("Guest")
		review = reviews.get_reviews(self.variant)["reviews"][0]

		self.assertEqual(review["reviewer"], "Customer")
		self.assertNotIn("@", review["replied_by"])
		self.assertNotEqual(review["replied_by"], "Administrator")
		self.assertNotIn(self.shopper, frappe.as_json(review))

	def test_a_review_with_no_reply_names_no_replier(self):
		self.make_review(published=True)

		frappe.set_user("Guest")
		self.assertIsNone(reviews.get_reviews(self.variant)["reviews"][0]["replied_by"])

	def test_negative_paging_is_clamped_instead_of_failing(self):
		self.make_review(published=True)

		frappe.set_user("Guest")
		for start, page_length in ((-5, 10), (0, -3), (-1, -1)):
			with self.subTest(start=start, page_length=page_length):
				payload = reviews.get_reviews(self.variant, start=start, page_length=page_length)
				self.assertEqual(len(payload["reviews"]), 1)


class TestCancelChecksOwnerFirst(IntegrationTestCase):
	def setUp(self):
		self.outsider = make_website_user()
		self.addCleanup(frappe.set_user, "Administrator")

	def test_another_shoppers_order_is_not_found_whatever_its_status(self):
		draft = make_test_sales_order(submit=False)
		cancelled = make_test_sales_order()
		cancelled.cancel()

		frappe.set_user(self.outsider)
		for order in (draft, cancelled):
			with self.subTest(status=order.status):
				with self.assertRaisesRegex(frappe.DoesNotExistError, "not found"):
					cancel_shopper_order(order.name)

	def test_another_shoppers_order_takes_no_row_lock(self):
		order = make_test_sales_order()

		frappe.set_user(self.outsider)
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
			self.assertRaises(frappe.DoesNotExistError, cancel_shopper_order, order.name)

		queries = [str(call.args[0]).lower() for call in sql.call_args_list]
		self.assertFalse([query for query in queries if "for update" in query])

	def test_an_unknown_order_is_not_found(self):
		frappe.set_user(self.outsider)
		self.assertRaises(frappe.DoesNotExistError, cancel_shopper_order, "SAL-ORD-DOES-NOT-EXIST")
