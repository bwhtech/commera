# Copyright (c) 2026, company@bwhstudios.com and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime, sha256_hash

from commera.abandoned_checkout.recovery import has_recent_recovery_send
from commera.abandoned_checkout.tracker import (
	ABANDONED_CHECKOUT_DOCTYPE,
	find_recent_order_for_checkout,
	mark_checkout_recovered,
	record_checkout_activity,
)
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.prices import price_regular_lines
from commera.checkout.taxes import get_tax_rule_template
from commera.commera.doctype.commera_cart.commera_cart import keep_guest_cart, set_guest_cart_key
from commera.customers.party import create_party, get_party
from commera.localization.market_prices import MarketPrices
from commera.orders.access import (
	FULL_ACCESS,
	get_key_access,
	get_order_access,
	reset_order_access_key,
	send_order_link_email,
	validate_document_access,
)
from commera.sdk import account, checkout
from commera.sdk import cart as cart_sdk
from commera.tests import test_cart_checkout, test_plugin_events, test_sdk_checkout
from commera.tests.test_admin_orders import ensure_fiscal_year, make_test_sales_order
from commera.tests.test_order_access import make_staff_user, make_website_user
from commera.tests.test_sdk_checkout import BILLING_ADDRESS
from commera.tests.test_storefront_account import ADDRESS

CUSTOMER_RATE = 11.0


def make_email() -> str:
	return f"zz-owner-{frappe.generate_hash(length=8)}@example.com"


class GuestCheckoutTestCase(IntegrationTestCase):
	create_shopper = test_cart_checkout.TestCartCheckout.create_shopper
	create_item = test_cart_checkout.TestCartCheckout.create_item
	list_item = test_plugin_events.TestPluginEvents.list_item
	send_cart_token = test_sdk_checkout.TestSdkCheckout.send_cart_token
	allow_guest_checkout = test_sdk_checkout.TestSdkCheckout.allow_guest_checkout

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.cache.delete_keys("rl:*127.0.0.1*")
		ensure_fiscal_year()
		settings = frappe.get_cached_doc("Commera Settings")
		self.default_price_list = settings.get_default_price_list()
		self.sale_price_list = settings.get_sale_price_list()
		self.warehouse = settings.ecommerce_warehouse
		self.item = self.create_item(sale_rate=test_cart_checkout.SALE_RATE)
		self.list_item(self.item)
		self.allow_guest_checkout()
		self.email = make_email()

	def set_customer_price(self, customer: str):
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": self.item,
				"price_list": self.sale_price_list,
				"price_list_rate": CUSTOMER_RATE,
				"customer": customer,
			}
		).insert(ignore_permissions=True)

	def open_guest_checkout(self, token: str | None = None, email: str | None = None) -> dict:
		self.token = token or frappe.generate_hash(length=32)
		self.send_cart_token(self.token)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		return checkout.set_addresses(BILLING_ADDRESS, email=email or self.email)

	def get_cart_party(self, state: dict) -> str:
		return frappe.db.get_value("Quotation", state["cart"], "party_name")


class TestGuestCheckoutCustomer(GuestCheckoutTestCase):
	def test_an_email_of_a_customer_gives_a_guest_none_of_its_terms(self):
		customer, contact = create_party(self.email, "ZZ Known Buyer")
		self.set_customer_price(customer.name)
		tax_template = frappe.get_doc(
			{
				"doctype": "Sales Taxes and Charges Template",
				"title": f"ZZ Buyer {frappe.generate_hash(length=6)}",
				"company": frappe.db.get_single_value("Commera Settings", "company"),
				"taxes": [],
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Tax Rule",
				"tax_type": "Sales",
				"customer": customer.name,
				"use_for_shopping_cart": 1,
				"sales_tax_template": tax_template.name,
				"company": tax_template.company,
			}
		).insert(ignore_permissions=True)

		state = self.open_guest_checkout()

		quotation = frappe.get_doc("Quotation", state["cart"])
		self.assertEqual(state["summary"]["items_total"], test_cart_checkout.SALE_RATE)
		self.assertNotEqual(quotation.taxes_and_charges, tax_template.name)
		self.assertNotEqual(quotation.party_name, customer.name)
		self.assertEqual(quotation.contact_email, self.email)
		self.assertFalse(
			frappe.db.exists("Dynamic Link", {"parenttype": "Address", "link_name": customer.name})
		)
		contact.reload()
		self.assertEqual((contact.first_name, contact.phone_nos), ("ZZ Known Buyer", []))

		# Even a guest quotation linked to that customer still prices and taxes as a public shopper.
		quotation.party_name = customer.name
		quotation.items[0].price_list_rate = 0
		price_regular_lines(quotation, MarketPrices.current())
		self.assertEqual(quotation.items[0].price_list_rate, test_cart_checkout.SALE_RATE)
		self.assertNotEqual(get_tax_rule_template(quotation), tax_template.name)

	def test_a_signed_in_shopper_keeps_their_customer_and_its_price(self):
		shopper = self.create_shopper()
		frappe.set_user(shopper)
		customer = get_party().name
		self.set_customer_price(customer)
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])

		state = checkout.set_addresses(BILLING_ADDRESS)

		self.assertEqual(self.get_cart_party(state), customer)
		self.assertEqual(state["summary"]["items_total"], CUSTOMER_RATE)

	def test_a_guest_keeps_one_customer_while_the_checkout_is_open(self):
		create_party(self.email, "ZZ Known Buyer")

		first = self.open_guest_checkout()
		customer = self.get_cart_party(first)
		second = checkout.set_addresses(
			{**BILLING_ADDRESS, "address_line1": "9 New Street"}, email=self.email
		)

		self.assertEqual(second["cart"], first["cart"])
		self.assertEqual(self.get_cart_party(second), customer)

	def test_a_guest_leaves_a_customer_that_an_account_has_taken_over(self):
		first = self.open_guest_checkout()
		customer = self.get_cart_party(first)
		shopper = self.make_account(self.email)
		frappe.set_user(shopper)
		self.assertEqual(get_party().name, customer)
		addresses = {address["name"] for address in account.list_addresses()}

		self.send_cart_token(self.token)
		second = checkout.set_addresses(
			{**BILLING_ADDRESS, "address_line1": "9 New Street"}, email=self.email
		)

		self.assertEqual(second["cart"], first["cart"])
		self.assertNotEqual(self.get_cart_party(second), customer)
		frappe.set_user(shopper)
		self.assertEqual({address["name"] for address in account.list_addresses()}, addresses)

	def test_a_guest_never_renames_the_account_of_the_email(self):
		shopper = self.make_account(self.email, first_name=self.email.split("@")[0])

		self.open_guest_checkout()

		self.assertEqual(frappe.db.get_value("User", shopper, "first_name"), self.email.split("@")[0])

	def test_a_guest_is_not_told_that_a_customer_has_their_name(self):
		create_party(make_email(), "ZZ Shopper")
		frappe.local.message_log = []

		self.open_guest_checkout()

		self.assertEqual(frappe.local.message_log, [])

	def make_account(self, email: str, first_name: str = "ZZ Owner") -> str:
		frappe.set_user("Administrator")
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": first_name, "send_welcome_email": 0}
		)
		return user.insert(ignore_permissions=True).name


class TestGuestCartToken(GuestCheckoutTestCase):
	def place_guest_order(self) -> tuple[str, str]:
		frappe.db.set_single_value("Commera Settings", "cod_enabled", 1)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		state = self.open_guest_checkout()
		session = checkout.start_payment(COD_PAYMENT_MODE, state["summary"]["cash_on_delivery"]["total"])
		order = checkout.complete(session["reference_id"])["order"]
		self.assertTrue(order["link"])
		return session["reference_id"], order["name"]

	def assert_token_opens_nothing(self, token: str, reference: str):
		self.send_cart_token(token)
		with self.assertRaises(frappe.PermissionError):
			checkout.complete(reference)

	def test_signing_in_ends_the_guest_checkout_for_the_old_token(self):
		shopper = self.create_shopper()
		state = self.open_guest_checkout()

		frappe.set_user(shopper)
		keep_guest_cart()

		self.assertEqual(len(cart_sdk.get_priced_cart()["lines"]), 1)
		self.send_cart_token(self.token)
		self.assertIsNone(checkout.get())
		self.assertTrue(frappe.db.get_value("Quotation", state["cart"], "custom_guest_cart_key"))
		self.assertFalse(frappe.db.exists(ABANDONED_CHECKOUT_DOCTYPE, {"cart_key": sha256_hash(self.token)}))

	def test_signing_in_ends_a_guest_checkout_without_a_server_cart(self):
		shopper = self.create_shopper()
		state = self.open_guest_checkout()
		frappe.db.delete("Commera Cart", {"cart_key": sha256_hash(self.token)})

		frappe.set_user(shopper)
		keep_guest_cart()

		self.send_cart_token(self.token)
		self.assertIsNone(checkout.get())
		self.assertEqual(frappe.db.get_value("Quotation", state["cart"], "docstatus"), 0)

	def test_a_claimed_cart_takes_its_placed_orders_along(self):
		reference, order = self.place_guest_order()
		new_token = frappe.generate_hash(length=32)

		set_guest_cart_key(sha256_hash(self.token), sha256_hash(new_token))

		self.assert_token_opens_nothing(self.token, reference)
		self.send_cart_token(new_token)
		self.assertEqual(checkout.complete(reference)["order"]["name"], order)

	def test_a_token_opens_the_confirmation_for_a_day(self):
		reference, order = self.place_guest_order()
		self.assertEqual(checkout.complete(reference)["order"]["name"], order)

		frappe.db.set_value(
			"Sales Order Item",
			{"parent": order},
			"creation",
			add_to_date(now_datetime(), hours=-25),
			update_modified=False,
		)

		self.assert_token_opens_nothing(self.token, reference)

	def test_a_new_order_link_retires_the_token_and_keeps_the_order_a_guests(self):
		reference, order = self.place_guest_order()

		with patch("commera.emails.notifications.send_order_email"):
			send_order_link_email(order, self.email)

		self.assert_token_opens_nothing(self.token, reference)
		frappe.set_user("Administrator")
		user = frappe.get_doc({"doctype": "User", "email": self.email, "first_name": "ZZ"}).insert()
		frappe.set_user(user.name)
		self.assertEqual(get_order_access(order), "owner")


class TestPartyOfAnEmail(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.shopper = make_website_user()

	def remove_portal_users(self, customer: str):
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Customer", customer)
		doc.set("portal_users", [])
		doc.save()

	def test_a_removed_portal_user_does_not_come_back_through_a_contact(self):
		frappe.set_user(self.shopper)
		customer = get_party().name
		account.save_address(ADDRESS)
		self.remove_portal_users(customer)

		frappe.set_user(self.shopper)
		self.assertEqual(account.list_addresses(), [])
		self.assertIsNone(get_party(create=False))
		self.assertNotEqual(get_party().name, customer)
		self.assertFalse(frappe.db.exists("Portal User", {"parent": customer, "user": self.shopper}))

	def test_staff_can_add_a_removed_portal_user_again(self):
		frappe.set_user(self.shopper)
		customer = get_party().name
		self.remove_portal_users(customer)
		doc = frappe.get_doc("Customer", customer)
		doc.append("portal_users", {"user": self.shopper})
		doc.save()

		frappe.set_user(self.shopper)
		self.assertEqual(get_party(create=False).name, customer)

	def test_a_contact_email_joins_only_a_persons_unused_customer(self):
		def make_company(customer):
			customer.db_set("customer_type", "Company")

		def add_another_account(customer):
			customer.append("portal_users", {"user": make_website_user()})
			customer.save()

		def bind_contact_to_another_account(customer):
			contact = frappe.db.get_value("Contact Email", {"email_id": self.shopper}, "parent")
			frappe.db.set_value("Contact", contact, "user", make_website_user())

		def add_another_persons_contact(customer):
			contact = frappe.get_doc({"doctype": "Contact", "first_name": "ZZ Colleague"})
			contact.append("email_ids", {"email_id": make_email(), "is_primary": 1})
			contact.append("links", {"link_doctype": "Customer", "link_name": customer.name})
			contact.insert()

		def add_another_users_contact_without_email(customer):
			contact = frappe.get_doc(
				{"doctype": "Contact", "first_name": "ZZ Account", "user": make_website_user()}
			)
			contact.append("links", {"link_doctype": "Customer", "link_name": customer.name})
			contact.insert()

		for change in (
			make_company,
			add_another_account,
			bind_contact_to_another_account,
			add_another_persons_contact,
			add_another_users_contact_without_email,
			None,
		):
			with self.subTest(change=change and change.__name__):
				frappe.set_user("Administrator")
				self.shopper = make_website_user()
				customer, _contact = create_party(self.shopper, "ZZ Contact Person")
				if change:
					change(customer)
				frappe.clear_document_cache("Customer", customer.name)
				frappe.set_user(self.shopper)

				party = get_party(create=False)

				self.assertEqual(party and party.name, None if change else customer.name)

	def test_a_portal_user_of_a_company_keeps_it(self):
		customer, _contact = create_party(self.shopper, "ZZ Trading", portal_user=self.shopper)
		customer.db_set("customer_type", "Company")

		frappe.set_user(self.shopper)
		self.assertEqual(get_party(create=False).name, customer.name)

	def test_a_shopper_cannot_change_their_email(self):
		frappe.set_user(self.shopper)
		user = frappe.get_doc("User", self.shopper)
		user.email = make_email()
		with self.assertRaises(frappe.PermissionError):
			user.save()
		user.reload()
		user.email = make_email()
		with self.assertRaises(frappe.PermissionError):
			user.save(ignore_permissions=True)
		self.assertEqual(account.update_profile("Asha")["email"], self.shopper)

		frappe.set_user("Administrator")
		user.reload()
		user.email = make_email()
		user.save()
		self.assertNotEqual(frappe.db.get_value("User", self.shopper, "email"), self.shopper)


class TestAddressOwner(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")

	def test_a_shopper_cannot_change_an_address_of_another_customer(self):
		other, shopper = make_website_user(), make_website_user()
		frappe.set_user(other)
		name = account.save_address(ADDRESS)["name"]
		frappe.set_user(shopper)
		own_customer = get_party().name
		frappe.db.set_value("Address", name, "owner", shopper)
		address = frappe.get_doc("Address", name)

		address.city = "Elsewhere"
		with self.assertRaises(frappe.PermissionError):
			address.save()
		address.reload()
		address.append("links", {"link_doctype": "Customer", "link_name": own_customer})
		with self.assertRaises(frappe.PermissionError):
			address.save()

	def test_a_guest_cannot_file_an_address_on_a_customer(self):
		customer, _contact = create_party(make_email(), "ZZ Known Buyer")
		address = frappe.get_doc(
			{
				"doctype": "Address",
				**ADDRESS,
				"links": [{"link_doctype": "Customer", "link_name": customer.name}],
			}
		)
		frappe.set_user("Guest")

		with self.assertRaises(frappe.PermissionError):
			address.run_method("validate")

		unlinked = frappe.get_doc({"doctype": "Address", **ADDRESS})
		with self.assertRaises(frappe.PermissionError):
			unlinked.run_method("validate")

	def test_a_shopper_cannot_change_an_unlinked_address_they_do_not_own(self):
		shopper = make_website_user()
		name = (
			frappe.get_doc(
				{
					"doctype": "Address",
					"address_title": f"ZZ Unlinked {frappe.generate_hash(length=6)}",
					**ADDRESS,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		frappe.set_user(shopper)
		unlinked = frappe.get_doc("Address", name)
		unlinked.city = "Elsewhere"
		unlinked._doc_before_save = frappe.get_doc("Address", name)

		with self.assertRaises(frappe.PermissionError):
			unlinked.run_method("validate")


class TestOrderOwner(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.order = make_test_sales_order()

	def test_an_order_a_guest_session_made_needs_its_key(self):
		self.order.db_set("owner", "Guest")
		key = reset_order_access_key(self.order)
		frappe.set_user("Guest")

		with self.assertRaises(frappe.PermissionError):
			validate_document_access("Sales Order", self.order.name)
		with self.assertRaises(frappe.PermissionError):
			account.get_order(self.order.name)
		with self.assertRaises(frappe.PermissionError):
			account.get_order_tracking(self.order.name)
		self.assertEqual(account.get_order(self.order.name, key)["access"], FULL_ACCESS)

	def test_a_key_replaced_while_the_order_opens_never_widens_access(self):
		key = reset_order_access_key(self.order)
		self.order.db_set("custom_order_access_key_issued_on", add_to_date(now_datetime(), days=-400))
		frappe.set_user("Guest")

		def read_key_then_replace_it(order, given_key):
			access = get_key_access(order, given_key)
			reset_order_access_key(self.order)
			return access

		with patch("commera.orders.access.get_key_access", side_effect=read_key_then_replace_it):
			opened = account.get_order(self.order.name, key)

		self.assertEqual((opened["access"], opened["email"]), ("limited", None))

	def test_staff_who_may_read_orders_open_one_in_full(self):
		frappe.set_user(make_staff_user("Sales User"))
		self.assertEqual(account.get_order(self.order.name)["access"], FULL_ACCESS)


class TestAbandonedCheckoutOwner(GuestCheckoutTestCase):
	def record(self, user: str | None = None, token: str | None = None) -> str:
		if user:
			frappe.set_user(user)
		else:
			self.send_cart_token(token or frappe.generate_hash(length=32))
		cart_sdk.add_lines([{"item_code": self.item, "qty": 1}])
		return record_checkout_activity(email=self.email)

	def setUp(self):
		super().setUp()
		self.email = self.shopper = self.create_shopper()

	def test_a_guest_who_types_an_email_starts_their_own_record(self):
		own = self.record(self.shopper)
		before = frappe.get_doc(ABANDONED_CHECKOUT_DOCTYPE, own).as_dict()
		token = frappe.generate_hash(length=32)

		guest = self.record(token=token)
		other_guest = self.record()

		self.assertEqual(len({own, guest, other_guest}), 3)
		self.assertEqual(frappe.get_doc(ABANDONED_CHECKOUT_DOCTYPE, own).as_dict(), before)
		self.assertIsNone(frappe.db.get_value(ABANDONED_CHECKOUT_DOCTYPE, guest, "user"))
		self.assertEqual(self.record(token=token), guest)
		# A shopper's own open record stays theirs even after a newer guest record uses their email.
		self.assertEqual(self.record(self.shopper), own)

	def test_an_account_takes_over_a_guest_record_of_its_email(self):
		token = frappe.generate_hash(length=32)
		guest = self.record(token=token)

		self.assertEqual(self.record(self.shopper), guest)

		self.assertEqual(
			frappe.db.get_value(ABANDONED_CHECKOUT_DOCTYPE, guest, ["user", "cart_key"]), (self.shopper, None)
		)
		self.send_cart_token(token)
		frappe.db.delete("Commera Cart", {"cart_key": sha256_hash(token)})
		self.assertNotEqual(self.record(token=token), guest)

	def test_a_guest_order_closes_only_guest_records_of_its_email(self):
		own, guest = self.record(self.shopper), self.record()
		frappe.set_user("Administrator")
		order = make_test_sales_order()
		order.db_set({"contact_email": self.email, "order_type": "Shopping Cart"})

		checkouts = {name: frappe.get_doc(ABANDONED_CHECKOUT_DOCTYPE, name) for name in (own, guest)}
		self.assertIsNone(find_recent_order_for_checkout(checkouts[own]))
		self.assertEqual(find_recent_order_for_checkout(checkouts[guest]), order.name)
		mark_checkout_recovered(order)
		self.assertEqual(
			[frappe.db.get_value(ABANDONED_CHECKOUT_DOCTYPE, name, "status") for name in (own, guest)],
			["In Progress", "Recovered"],
		)

		order.db_set("owner", self.shopper)
		mark_checkout_recovered(order, shopper=self.shopper)
		self.assertEqual(frappe.db.get_value(ABANDONED_CHECKOUT_DOCTYPE, own, "status"), "Recovered")

	def test_a_guest_recovery_email_does_not_hold_back_the_accounts_own(self):
		own, guest, later_guest = self.record(self.shopper), self.record(), self.record()
		frappe.db.set_value(
			ABANDONED_CHECKOUT_DOCTYPE,
			guest,
			{"recovery_email_status": "Sent", "recovery_email_sent_at": now_datetime()},
		)

		self.assertFalse(has_recent_recovery_send(frappe.get_doc(ABANDONED_CHECKOUT_DOCTYPE, own)))
		self.assertTrue(has_recent_recovery_send(frappe.get_doc(ABANDONED_CHECKOUT_DOCTYPE, later_guest)))


class TestOwnershipPatches(GuestCheckoutTestCase):
	def test_customers_with_a_removed_portal_user_are_left_to_staff(self):
		from commera.patches.keep_removed_portal_users_out import execute

		removed, replaced, kept = (create_party(make_email(), "ZZ Buyer")[0] for _index in range(3))
		for customer, data in (
			(removed.name, {"removed": [["portal_users", {"user": "zz@example.com"}]]}),
			(
				replaced.name,
				{
					"row_changed": [
						["portal_users", 1, "row-1", [["user", "old@example.com", "new@example.com"]]]
					]
				},
			),
			(kept.name, {"added": [["portal_users", {"user": "zz@example.com"}]]}),
		):
			frappe.get_doc(
				{
					"doctype": "Version",
					"ref_doctype": "Customer",
					"docname": customer,
					"data": frappe.as_json(data),
				}
			).insert(ignore_permissions=True)

		execute()

		self.assertEqual(
			[
				frappe.db.get_value("Customer", customer.name, "commera_staff_manage_portal_users")
				for customer in (removed, replaced, kept)
			],
			[1, 1, 0],
		)

	def test_open_guest_checkouts_leave_older_customers_unless_being_paid(self):
		from commera.patches.restart_guest_checkouts_on_existing_customers import execute

		states = {name: self.open_guest_checkout(email=make_email()) for name in ("own", "older", "paying")}
		frappe.set_user("Administrator")
		for name in ("older", "paying"):
			frappe.db.set_value(
				"Customer",
				self.get_cart_party(states[name]),
				"creation",
				add_to_date(now_datetime(), days=-9),
			)
		request = frappe.new_doc("Gateway Payment Request")
		request.update(
			{"ref_doctype": "Quotation", "ref_docname": states["paying"]["cart"], "status": "Pending"}
		)
		request.name = frappe.generate_hash(length=10)
		request.db_insert()
		keys = {name: self.get_key(state) for name, state in states.items()}

		execute()

		changed = {name for name, state in states.items() if self.get_key(state) != keys[name]}
		self.assertEqual(changed, {"older"})
		self.assertTrue(self.get_key(states["older"]))

	def get_key(self, state: dict) -> str:
		return frappe.db.get_value("Quotation", state["cart"], "custom_guest_cart_key")
