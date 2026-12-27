# Copyright (c) 2026, company@bwhstudios.com and Contributors

import frappe
from frappe.tests import IntegrationTestCase

from commera.checkout.addresses import add_billing_address, add_customer_address, add_shipping_address
from commera.core import get_address_docs, get_recipient_name
from commera.notifications import get_order_addresses
from commera.sdk import account
from commera.utils import format_addresses

COUNTRY = "Saudi Arabia"


class TestAddressRecipientName(IntegrationTestCase):
	def setUp(self):
		self.customer = make_customer()

	def test_a_checkout_address_shows_the_customer_name_not_its_title(self):
		billing = add_billing_address(self.customer.name, {"billing_address": self.checkout_address("1")})
		shipping = add_shipping_address(self.customer.name, {"shipping_address": self.checkout_address("2")})

		self.assertTrue(billing.address_title.startswith("Shop Billing Address - "))
		addresses = {address.name: address for address in get_address_docs(self.customer)}
		for address in (billing, shipping):
			with self.subTest(address_type=address.address_type):
				self.assertEqual(addresses[address.name].recipient_name, self.customer.customer_name)
				self.assertEqual(
					account.get_address_result(address, self.customer)["recipient_name"],
					self.customer.customer_name,
				)

	def test_an_order_names_the_customer_not_the_checkout_address_title(self):
		billing = add_billing_address(self.customer.name, {"billing_address": self.checkout_address("6")})
		shipping = add_shipping_address(self.customer.name, {"shipping_address": self.checkout_address("7")})
		order = frappe._dict(
			customer=self.customer.name,
			customer_name=self.customer.customer_name,
			customer_address=billing.name,
			address_display="6 Recipient Street",
			shipping_address_name=shipping.name,
			shipping_address="7 Recipient Street",
		)

		addresses = get_order_addresses(order)
		for address_type in ("shipping", "billing"):
			with self.subTest(address_type=address_type):
				self.assertEqual(addresses[address_type]["name"], self.customer.customer_name)

	def test_a_checkout_address_follows_a_changed_customer_name(self):
		address = add_shipping_address(self.customer.name, {"shipping_address": self.checkout_address("4")})
		self.customer.db_set("customer_name", "ZZ Renamed Shopper")

		(listed,) = get_address_docs(self.customer)
		self.assertEqual(listed.recipient_name, "ZZ Renamed Shopper")
		self.assertEqual(address.address_title, f"Shop Shipping Address - {self.customer.name}")

	def test_a_typed_title_naming_another_customer_does_not_show_their_name(self):
		other = make_customer()
		other.db_set("customer_name", "ZZ Private Name")
		title = f"Shop Billing Address - {other.name}"
		add_customer_address(
			self.customer.name,
			{"address_title": title, "address_type": "Billing", **self.address_values("5")},
		)

		(listed,) = get_address_docs(self.customer)
		self.assertEqual(listed.recipient_name, other.name)

	def test_a_title_the_shopper_chose_is_the_recipient_name(self):
		address = add_customer_address(
			self.customer.name,
			{"address_title": "Mona Ali", "address_type": "Shipping", **self.address_values("3")},
		)

		(listed,) = format_addresses(get_address_docs(self.customer), "Shipping")
		self.assertEqual(listed["recipient_name"], "Mona Ali")
		self.assertEqual(account.get_address_result(address, self.customer)["recipient_name"], "Mona Ali")

	def test_a_generated_title_without_its_customer_falls_back_to_the_name_in_it(self):
		address = {"address_title": "Shop Shipping Address - ZZ Gone Customer", "address_type": "Shipping"}

		self.assertEqual(get_recipient_name(address, self.customer), "ZZ Gone Customer")

	def test_an_address_without_a_title_has_no_recipient_name(self):
		self.assertIsNone(
			get_recipient_name({"address_title": " ", "address_type": "Billing"}, self.customer)
		)

	def checkout_address(self, number: str) -> dict:
		return {
			"full_address": f"{number} Recipient Street",
			"city": "Riyadh",
			"country": COUNTRY,
			"phone_number": f"+96650000000{number}",
		}

	def address_values(self, number: str) -> dict:
		return {
			"address_line1": f"{number} Recipient Street",
			"city": "Riyadh",
			"country": COUNTRY,
		}


def make_customer():
	return frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": f"ZZ Recipient {frappe.generate_hash(length=8)}",
			"customer_type": "Individual",
		}
	).insert(ignore_permissions=True)
