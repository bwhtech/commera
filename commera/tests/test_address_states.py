import frappe
from frappe.tests import IntegrationTestCase

from commera.checkout.quotation import get_cart_quotation
from commera.localization.address_states import (
	AddressStateError,
	get_address_format,
	normalize_phone,
	normalize_state,
)
from commera.sdk import checkout
from commera.tests.test_checkout_charges import ShippingRuleTestCase
from commera.tests.test_sdk_checkout import BILLING_ADDRESS


class TestAddressStates(IntegrationTestCase):
	def test_a_country_lists_its_top_level_states_under_its_own_labels(self):
		india = get_address_format("India")
		emirates = get_address_format("United Arab Emirates")

		self.assertIn("Karnataka", india["states"])
		self.assertNotIn("Other Countries", india["states"])
		self.assertEqual((india["state_label"], india["postcode_label"]), ("State", "PIN code"))
		self.assertEqual(get_address_format("United States")["postcode_label"], "ZIP code")
		self.assertIn("Dubai", emirates["states"])
		self.assertEqual(emirates["state_label"], "Emirate")

	def test_a_country_without_states_keeps_free_text(self):
		self.assertEqual(get_address_format("Bermuda")["states"], [])
		self.assertEqual(normalize_state("Bermuda", " Hamilton "), "Hamilton")

	def test_a_typed_state_takes_the_listed_spelling(self):
		self.assertEqual(normalize_state("India", "  karnataka "), "Karnataka")
		self.assertEqual(normalize_state("India", "BIHĀR"), "Bihar")

	def test_a_state_of_another_country_is_refused(self):
		with self.assertRaises(AddressStateError):
			normalize_state("India", "California")

	def test_a_phone_is_saved_as_dial_code_and_digits(self):
		self.assertEqual(normalize_phone("+91 098765-43210"), "+91 9876543210")
		self.assertEqual(normalize_phone("+44 (0) 7400 123 456"), "+44 7400123456")

	def test_a_phone_without_a_separate_dial_code_is_left_as_typed(self):
		self.assertEqual(normalize_phone("+966500000001"), "+966500000001")
		self.assertEqual(normalize_phone("0501234567"), "0501234567")


class TestCheckoutAddressStates(ShippingRuleTestCase):
	def test_checkout_saves_the_listed_state_and_a_normalised_phone(self):
		self.fill_cart()

		checkout.set_addresses({**BILLING_ADDRESS, "state": "ar riyad", "phone": "+966 050 000 0001"})

		address = frappe.db.get_value(
			"Address", get_cart_quotation().customer_address, ["state", "phone"], as_dict=True
		)
		self.assertEqual((address.state, address.phone), ("Ar Riyad", "+966 500000001"))

	def test_checkout_refuses_a_state_the_country_does_not_have(self):
		self.fill_cart()

		with self.assertRaises(AddressStateError):
			checkout.set_addresses({**BILLING_ADDRESS, "state": "Dubai"})
