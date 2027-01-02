import json
import random

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.refunds import create_order_refund
from commera.api.storefront import account, checkout
from commera.checkout.addresses import add_customer_address
from commera.commera_payment_gateways.doctype.gateway_payment_request import test_gateway_payment_request
from commera.customers.party import get_party
from commera.orders.access import (
	OWNER_ACCESS,
	get_order_access,
	get_shopper_order_condition,
	reset_order_access_key,
	validate_document_access,
)
from commera.orders.shopper_view.order_detail import build_order_detail_view
from commera.sdk.types import CustomerAddress, CustomerProfile, ShopperOrderDetail, ShopperOrderPage
from commera.shop_themes.tests.test_commera_standard_catalog import IntegrationTestCommeraStandardCatalog
from commera.tests.test_admin_orders import COMPANY, make_test_sales_order
from commera.tests.test_cod_invoicing import deliver, make_cod_order
from commera.tests.test_order_access import make_website_user
from commera.tests.test_storefront_api import get_shopper_messages
from commera.www.account.orders.index import get_orders_list

ADDRESS = {
	"address_type": "Shipping",
	"address_line1": "12 Harbour Road",
	"city": "Kochi",
	"country": "India",
	"phone": "9876543210",
}


class TestStorefrontAccount(IntegrationTestCase):
	restore_locals = IntegrationTestCommeraStandardCatalog.restore_locals

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.shopper = make_website_user()
		self.other = make_website_user()

	def assert_shape(self, result: dict, shape):
		self.assertEqual(set(result), shape.__required_keys__ | shape.__optional_keys__)

	def test_a_guest_is_refused(self):
		frappe.set_user("Guest")
		for method in (account.get_profile, account.list_addresses, account.list_orders):
			with self.subTest(method.__name__), self.assertRaises(frappe.PermissionError):
				method()

	def test_a_shopper_reads_and_updates_their_profile(self):
		frappe.set_user(self.shopper)

		# User.mobile_no is unique across the site.
		phone = f"98{random.randrange(10**8):08d}"
		profile = account.update_profile("Asha", "Menon", phone)

		self.assert_shape(profile, CustomerProfile)
		self.assertEqual(
			(profile["email"], profile["full_name"], profile["phone"]),
			(self.shopper, "Asha Menon", phone),
		)
		self.assertEqual(account.update_profile("Asha Rani")["last_name"], "Menon")
		with self.assertRaises(frappe.ValidationError):
			account.update_profile(" ")

	def test_listing_addresses_creates_no_customer(self):
		frappe.set_user(self.shopper)

		self.assertEqual(account.list_addresses(), [])
		self.assertFalse(frappe.db.exists("Portal User", {"user": self.shopper}))

	def test_a_shopper_adds_updates_and_deletes_their_address(self):
		frappe.set_user(self.shopper)

		added = account.save_address(ADDRESS)
		updated = account.save_address({"name": added["name"], "city": "Kollam"})

		self.assert_shape(added, CustomerAddress)
		self.assertEqual(updated["city"], "Kollam")
		self.assertFalse(updated["is_primary_address"])
		self.assertEqual([address["name"] for address in account.list_addresses()], [added["name"]])
		account.delete_address(added["name"])
		self.assertEqual(account.list_addresses(), [])

	def test_a_shopper_cannot_touch_another_shoppers_address(self):
		frappe.set_user(self.other)
		address = account.save_address(ADDRESS)["name"]
		frappe.set_user(self.shopper)

		frappe.local.message_log = []
		with self.assertRaises(frappe.DoesNotExistError):
			account.save_address({"name": address, "city": "Elsewhere"})
		self.assertEqual(get_shopper_messages(), [f"Address {address} not found"])
		with self.assertRaises(frappe.ValidationError):
			account.delete_address(address)
		self.assertNotIn(address, [row["name"] for row in account.list_addresses()])
		self.assertEqual(frappe.db.get_value("Address", address, "city"), ADDRESS["city"])

	def test_a_guest_checkout_address_on_the_shoppers_customer_is_theirs(self):
		frappe.set_user(self.shopper)
		customer = get_party(self.shopper).name
		frappe.set_user(self.other)
		other_customer = get_party(self.other).name
		frappe.set_user("Administrator")
		guest_address = add_customer_address(customer, {**ADDRESS, "address_line1": "Guest checkout"})
		guest_address.db_set("owner", "Guest")
		elsewhere = add_customer_address(other_customer, {**ADDRESS, "address_line1": "Elsewhere"})
		elsewhere.db_set("owner", self.shopper)
		frappe.set_user(self.shopper)

		self.assertEqual(
			account.save_address({"name": guest_address.name, "city": "Kollam"})["city"], "Kollam"
		)
		account.delete_address(guest_address.name)
		self.assertFalse(frappe.db.exists("Address", guest_address.name))
		with self.assertRaises(frappe.DoesNotExistError):
			account.save_address({"name": elsewhere.name, "city": "Kollam"})
		with self.assertRaises(frappe.ValidationError):
			account.delete_address(elsewhere.name)

	def test_a_shopper_cannot_link_an_address_to_another_shoppers_customer(self):
		frappe.set_user(self.other)
		victim = get_party(self.other).name
		frappe.set_user(self.shopper)
		own = get_party(self.shopper).name

		def new_address(customer: str):
			links = [{"link_doctype": "Customer", "link_name": customer}]
			return frappe.get_doc({"doctype": "Address", **ADDRESS, "is_primary_address": 1, "links": links})

		with self.assertRaises(frappe.PermissionError):
			new_address(victim).insert()
		address = new_address(own).insert()
		address.links[0].link_name = victim
		with self.assertRaises(frappe.PermissionError):
			address.save()
		frappe.set_user(self.other)
		self.assertEqual(account.list_addresses(), [])

	def test_a_shopper_can_edit_an_address_with_a_staff_added_link(self):
		frappe.set_user(self.other)
		victim = get_party(self.other).name
		frappe.set_user(self.shopper)
		address_name = account.save_address(ADDRESS)["name"]

		frappe.set_user("Administrator")
		address = frappe.get_doc("Address", address_name)
		address.append("links", {"link_doctype": "Company", "link_name": COMPANY})
		address.save()

		frappe.set_user(self.shopper)
		address.reload()
		address.phone = "9876543211"
		address.save()
		address.reload()
		self.assertEqual(address.phone, "9876543211")
		staff_link = next(link for link in address.links if link.link_doctype == "Company")
		self.assertEqual(staff_link.link_name, COMPANY)

		address.append("links", {"link_doctype": "Customer", "link_name": victim})
		with self.assertRaises(frappe.PermissionError):
			address.save()

	def test_an_address_type_other_than_billing_or_shipping_is_refused(self):
		frappe.set_user(self.shopper)

		with self.assertRaisesRegex(frappe.ValidationError, "Address type must be one of"):
			account.save_address({**ADDRESS, "address_type": "Office"})
		self.assertEqual(account.save_address({**ADDRESS, "address_type": None})["address_type"], "Shipping")

	def test_a_guest_order_placed_with_the_shoppers_email_is_theirs_everywhere(self):
		guest = self.make_order(contact_email=self.shopper, guest_cart=True)
		other_email = self.make_order(contact_email=self.other, guest_cart=True)
		signed_in = self.make_order(owner=self.other, contact_email=self.shopper)
		# Checkout lowercases contact_email; the User keeps the case the shopper signed up with.
		frappe.db.set_value("User", self.shopper, "email", self.shopper.upper())
		frappe.set_user(self.shopper)

		self.assertEqual(get_order_access(guest), OWNER_ACCESS)
		self.assertIsNone(get_order_access(other_email))
		self.assertIsNone(get_order_access(signed_in))
		_, listed = get_orders_list([guest, other_email, signed_in])
		self.assertEqual([order.name for order in listed], [guest])
		self.assertEqual([order["name"] for order in account.list_orders()["orders"]], [guest])

	def test_a_guest_order_placed_with_the_shoppers_email_opens_its_invoice_and_returns(self):
		guest = self.make_order(contact_email=self.shopper, guest_cart=True)
		other_email = self.make_order(contact_email=self.other, guest_cart=True)
		frappe.set_user(self.shopper)

		self.assertEqual(validate_document_access("Sales Order", guest).name, guest)
		with self.assertRaises(frappe.PermissionError):
			validate_document_access("Sales Order", other_email)

	def test_a_guest_session_matches_no_order(self):
		self.make_order(owner="Guest", contact_email=self.shopper, guest_cart=True)
		sales_order = frappe.qb.DocType("Sales Order")
		matched = (
			frappe.qb.from_(sales_order)
			.select(sales_order.name)
			.where(get_shopper_order_condition("Guest"))
			.run()
		)
		self.assertEqual(matched, ())

	def test_orders_hold_the_shoppers_own_and_their_guest_orders_only(self):
		own = self.make_order(owner=self.shopper)
		guest = self.make_order(contact_email=self.shopper, guest_cart=True)
		self.make_order(owner=self.other)
		# Booked to the shopper's email by a signed-in account, not by a guest: not the shopper's.
		self.make_order(owner=self.other, contact_email=self.shopper)
		frappe.set_user(self.shopper)

		page = account.list_orders(page_size=1)

		self.assert_shape(page, ShopperOrderPage)
		self.assertEqual((page["total"], page["page_size"]), (2, 1))
		names = {page["orders"][0]["name"], account.list_orders(page=2, page_size=1)["orders"][0]["name"]}
		self.assertEqual(names, {own, guest})
		order = account.get_order(guest)
		self.assert_shape(order, ShopperOrderDetail)
		self.assertEqual(order["access"], "owner")

	def test_a_shopper_cannot_read_another_shoppers_order(self):
		order = self.make_order(owner=self.other)
		reset_order_access_key(frappe.get_doc("Sales Order", order))
		frappe.set_user(self.shopper)

		for key in (None, "wrong-key"):
			frappe.local.message_log = []
			with self.subTest(key=key), self.assertRaises(frappe.PermissionError):
				account.get_order(order, key)
			self.assertEqual(get_shopper_messages(), [])

	def test_an_order_link_key_opens_the_order_for_a_guest(self):
		order = self.make_order(contact_email=self.shopper)
		key = reset_order_access_key(frappe.get_doc("Sales Order", order))
		frappe.set_user("Guest")

		opened = account.get_order(order, key)

		self.assert_shape(opened, ShopperOrderDetail)
		self.assertEqual((opened["name"], opened["access"], opened["email"]), (order, "full", self.shopper))

	def test_a_wrong_or_missing_key_is_refused_alike(self):
		order = self.make_order(contact_email=self.shopper)
		reset_order_access_key(frappe.get_doc("Sales Order", order))
		frappe.set_user("Guest")

		for key in (None, "", "wrong-key"):
			frappe.local.message_log = []
			with self.subTest(key=key), self.assertRaises(frappe.PermissionError):
				account.get_order(order, key)
			self.assertEqual(get_shopper_messages(), [])

	def test_an_expired_order_link_hides_the_address_and_payment(self):
		order = self.make_order(contact_email=self.shopper)
		sales_order = frappe.get_doc("Sales Order", order)
		key = reset_order_access_key(sales_order)
		sales_order.db_set(
			{
				"custom_ecommerce_payment_mode": "COD",
				"custom_order_access_key_issued_on": frappe.utils.add_days(frappe.utils.now_datetime(), -10),
			}
		)
		frappe.db.set_single_value("Commera Settings", "guest_order_link_days", 7)
		frappe.set_user("Guest")

		opened = account.get_order(order, key)

		self.assertEqual(opened["access"], "limited")
		self.assertEqual(
			[opened[field] for field in ("shipping_address", "email", "phone", "payment_mode")], [None] * 4
		)
		self.assertEqual(opened["name"], order)

	def test_an_mpesa_order_shows_its_receipt_and_masked_phone_to_its_owner(self):
		order = self.make_order(owner=self.shopper)
		self.add_paid_request(order, "M-Pesa", "LGR7OWQX0R")
		card_order = self.make_order(owner=self.shopper)
		self.add_paid_request(card_order, test_gateway_payment_request.GATEWAY, "pi_test_card")
		frappe.set_user(self.shopper)

		opened = account.get_order(order)
		summary = build_order_detail_view(order)["payment_summary"]
		card_summary = build_order_detail_view(card_order)["payment_summary"]

		self.assertEqual(
			(opened["payment_receipt"], opened["payment_receipt_label"]), ("LGR7OWQX0R", "M-Pesa receipt")
		)
		self.assertEqual(
			(summary["receipt"], summary["receipt_label"], summary["paid_from"]),
			("LGR7OWQX0R", "M-Pesa receipt", "0708 \u2022\u2022\u2022 149"),
		)
		self.assertEqual((card_summary["receipt"], card_summary["receipt_label"]), (None, None))
		self.assertIsNone(account.get_order(card_order)["payment_receipt"])

	def test_refunded_payments_keep_the_order_and_only_shopper_facing_receipts(self):
		order = self.make_order(owner=self.shopper, contact_email=self.shopper)
		reset_order_access_key(frappe.get_doc("Sales Order", order))
		request = self.add_paid_request(order, "M-Pesa", "LGR7OWQX0R")
		card_order = self.make_order(owner=self.shopper, contact_email=self.shopper)
		card = self.add_paid_request(card_order, test_gateway_payment_request.GATEWAY, "pi_hidden")
		for status in ("Partially Refunded", "Refunded"):
			frappe.set_user("Administrator")
			request.db_set("status", status)
			card.db_set("status", status)
			frappe.set_user(self.shopper)
			with self.subTest(status=status):
				result = checkout.complete(request.name)
				self.assertEqual(result["status"], status)
				self.assertEqual(result["order"]["name"], order)
				self.assertEqual(result["payment"]["receipt"], "LGR7OWQX0R")
				self.assertEqual(result["payment"]["receipt_label"], "M-Pesa receipt")
				self.assertIsNone(result["payment"]["message"])
				self.assertIsNone(checkout.complete(card.name)["payment"]["receipt"])
				self.assertEqual(account.get_order(order)["payment_state"], status.lower().replace(" ", "_"))
		frappe.set_user(self.other)
		with self.assertRaises(frappe.PermissionError):
			checkout.complete(request.name)

	def test_the_owner_sees_a_cash_refund_on_the_confirmation(self):
		order = deliver(make_cod_order())
		order.db_set("owner", self.shopper)
		IntegrationTestCommeraStandardCatalog.setUp(self)
		for amount, expected in ((100, "partially_refunded"), (None, "refunded")):
			with self.subTest(state=expected):
				frappe.set_user("Administrator")
				create_order_refund(order.name, amount)
				frappe.set_user(self.shopper)
				status, html = IntegrationTestCommeraStandardCatalog.render(
					self,
					"pages/account/orders/confirmation.html",
					"/en/account/orders/confirmation",
					order_id=order.name,
				)
				self.assertEqual(status, 200)
				config = json.loads(html.split("order_confirmation(", 1)[1].split(")'", 1)[0])
				self.assertEqual(config["details"]["payment_state"], expected)

	def test_an_expired_order_link_hides_the_receipt_and_phone(self):
		order = self.make_order(contact_email=self.shopper)
		self.add_paid_request(order, "M-Pesa", "LGR7OWQX0R")
		sales_order = frappe.get_doc("Sales Order", order)
		key = reset_order_access_key(sales_order)
		sales_order.db_set(
			"custom_order_access_key_issued_on", frappe.utils.add_days(frappe.utils.now_datetime(), -10)
		)
		frappe.db.set_single_value("Commera Settings", "guest_order_link_days", 7)
		frappe.set_user("Guest")

		self.assertIsNone(account.get_order(order, key)["payment_receipt"])
		summary = build_order_detail_view(order, key)["payment_summary"]
		self.assertEqual((summary["receipt"], summary["paid_from"]), (None, None))

	def test_the_standard_order_page_shows_the_mpesa_receipt_and_paid_from(self):
		order = self.make_order(owner=self.shopper)
		self.add_paid_request(order, "M-Pesa", "LGR7OWQX0R")
		frappe.set_user(self.shopper)

		html = self.render_standard_order_page(order)

		self.assertIn("<dt>M-Pesa receipt</dt>", html)
		self.assertIn('<bdi dir="ltr" class="tabular">LGR7OWQX0R</bdi>', html)
		self.assertIn('aria-label="Copy M-Pesa receipt LGR7OWQX0R"', html)
		self.assertIn('data-copy-label="M-Pesa receipt copied"', html)
		self.assertIn("<dt>Paid from</dt>", html)
		self.assertIn("0708 \u2022\u2022\u2022 149", html)
		self.assertNotIn("mx-auto w-full", html)

	def test_an_expired_order_link_page_is_centred_and_hides_the_receipt(self):
		order = self.make_order(contact_email=self.shopper)
		self.add_paid_request(order, "M-Pesa", "LGR7OWQX0R")
		sales_order = frappe.get_doc("Sales Order", order)
		key = reset_order_access_key(sales_order)
		sales_order.db_set(
			"custom_order_access_key_issued_on", frappe.utils.add_days(frappe.utils.now_datetime(), -10)
		)
		frappe.db.set_single_value("Commera Settings", "guest_order_link_days", 7)
		frappe.set_user("Guest")

		html = self.render_standard_order_page(order, key=key)

		self.assertIn("mx-auto w-full flex max-w-5xl flex-col gap-6", html)
		self.assertNotIn("LGR7OWQX0R", html)
		self.assertNotIn("Paid from", html)

	def test_a_replaced_order_link_and_a_missing_order_get_the_same_store_page(self):
		order = self.make_order()
		sales_order = frappe.get_doc("Sales Order", order)
		old_key = reset_order_access_key(sales_order)
		reset_order_access_key(sales_order)
		frappe.set_user("Guest")
		IntegrationTestCommeraStandardCatalog.setUp(self)
		pages = []
		for order_id, key in ((order, old_key), ("ZZ-MISSING", old_key), (order, None)):
			form = {"order_id": order_id, "key": key} if key else {"order_id": order_id}
			with self.subTest(form=form):
				status, html = IntegrationTestCommeraStandardCatalog.render(
					self, "pages/account/orders/detail.html", "/en/account/orders/detail", **form
				)
				self.assertEqual(status, 403)
				self.assertIn("This order link no longer works", html)
				self.assertIn('/track-order" class="button-primary"', html)
				self.assertIn("/account/login?redirect-to=", html)
				pages.append(html.replace(order_id, "ORDER"))
		self.assertEqual(pages[0], pages[1])

	def render_standard_order_page(self, order: str, key: str | None = None) -> str:
		IntegrationTestCommeraStandardCatalog.setUp(self)
		form = {"order_id": order, "key": key} if key else {"order_id": order}
		status, html = IntegrationTestCommeraStandardCatalog.render(
			self, "pages/account/orders/detail.html", "/en/account/orders/detail", **form
		)
		self.assertEqual(status, 200)
		return html

	def add_paid_request(self, sales_order: str, gateway: str, receipt: str):
		frappe.set_user("Administrator")
		test_gateway_payment_request.TestMpesaPaymentRequest.configure_mpesa(self)
		test_gateway_payment_request.configure_stripe_gateway()
		self.addCleanup(test_gateway_payment_request.remove_stripe_gateway)
		payment_request = frappe.new_doc("Gateway Payment Request")
		payment_request.update(
			{
				"name": frappe.generate_hash(length=10),
				"gateway": gateway,
				"status": "Paid",
				"ref_doctype": "Sales Order",
				"ref_docname": sales_order,
				"gateway_transaction_ref": receipt,
				"customer_phone": "254708374149",
			}
		)
		# db_insert, not insert(): insert() opens a real gateway session.
		payment_request.db_insert()
		return payment_request

	def make_order(self, owner: str = "Administrator", contact_email=None, guest_cart=False) -> str:
		sales_order = make_test_sales_order()
		sales_order.db_set({"owner": owner, "contact_email": contact_email})
		frappe.get_doc(
			{
				"doctype": "Color Size Item",
				"parent": frappe.generate_hash(length=10),
				"parenttype": "Style Attribute Variant",
				"parentfield": "sizes",
				"item_code": sales_order.items[0].item_code,
				"size": "M",
			}
		).db_insert()
		if guest_cart:
			frappe.db.set_value(
				"Sales Order Item",
				sales_order.items[0].name,
				"prevdoc_docname",
				self.make_guest_cart(sales_order),
			)
		return sales_order.name

	def make_guest_cart(self, sales_order) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "Quotation",
					"quotation_to": "Customer",
					"party_name": sales_order.customer,
					"company": sales_order.company,
					"currency": sales_order.currency,
					"conversion_rate": 1,
					"order_type": "Shopping Cart",
					"custom_guest_cart_key": frappe.generate_hash(length=64),
					"items": [{"item_code": sales_order.items[0].item_code, "qty": 1, "rate": 10}],
				}
			)
			.insert(ignore_permissions=True)
			.name
		)


class TestFirstAddressRace(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")

	def test_a_new_shoppers_first_address_saves_while_their_contact_changes_elsewhere(self):
		frappe.db.rollback()
		shopper = make_website_user()
		frappe.db.commit()
		self.addCleanup(delete_committed_user, shopper)
		frappe.set_user(shopper)
		self.assertEqual(account.list_addresses(), [])

		worker_connection = frappe.database.get_db(
			socket=frappe.conf.db_socket,
			host=frappe.conf.db_host,
			port=frappe.conf.db_port,
			user=frappe.conf.db_user or frappe.conf.db_name,
			password=frappe.conf.db_password,
			cur_db_name=frappe.conf.db_name,
		)
		worker_connection.connect()
		worker_connection.sql(
			"update `tabContact` set modified = %s where `user` = %s", (frappe.utils.now(), shopper)
		)
		self.assertEqual(worker_connection._cursor.rowcount, 1)
		worker_connection.commit()
		worker_connection.close()

		added = account.save_address(ADDRESS)

		self.assertEqual([address["name"] for address in account.list_addresses()], [added["name"]])


def delete_committed_user(user: str):
	frappe.db.rollback()
	frappe.set_user("Administrator")
	for contact in frappe.get_all("Contact", filters={"user": user}, pluck="name"):
		frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
	frappe.delete_doc("User", user, force=True, ignore_permissions=True)
	frappe.db.commit()
