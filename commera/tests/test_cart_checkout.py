# Copyright (c) 2026, company@bwhstudios.com and Contributors
# The storefront checkout writes as the shopper, who has no Account read; see payments.save_cart_quotation.

from unittest.mock import Mock, patch

import frappe
from frappe.model.document import Document
from frappe.tests import IntegrationTestCase

from commera.api.storefront.browser_cart import (
	get_detail_for_cart_items,
	sync_server_cart,
	update_variant,
	validate_cart_stock,
)
from commera.api.storefront.browser_checkout import (
	apply_shipping_rule,
	confirm_payment,
	generate_quotation_for_cart,
	initiate_checkout_with_mode,
	set_delivery_option,
	update_quotation_address,
)
from commera.catalog.stock import get_available_stocks
from commera.checkout import addresses as checkout_addresses
from commera.checkout.approval import get_cod_total_key
from commera.checkout.charges import DELIVERY_CHARGE_DESCRIPTION, get_order_charge_lines
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.delivery import get_cart_context
from commera.checkout.quotation import get_cart_quotation
from commera.checkout.refusals import CheckoutPriceChangedError
from commera.checkout.review import update_delivery_charges
from commera.checkout.session import (
	get_open_gateway_payment_request,
	save_cart_quotation,
	validate_cart_is_not_in_checkout,
)
from commera.checkout.stock import MAX_CART_LINES, get_stock_shortfalls, validate_stock_available
from commera.checkout.totals import apply_delivery_option, get_checkout_summary
from commera.commera.doctype.commera_cart.commera_cart import get_session_cart
from commera.discounts.codes import add_code
from commera.sdk import cart as cart_sdk
from commera.shipping.pickup import get_pickup_addresses
from commera.shipping.rates import get_rate_request, get_request_fingerprint
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_server_cart import commit_on_other_connection
from commera.www.cart.checkout import get_context as get_checkout_context
from commera.www.cart.checkout import get_store_pickup_addresses

COUNTRY = "Saudi Arabia"
PIN_GEOJSON = frappe.as_json(
	{
		"type": "FeatureCollection",
		"features": [
			{
				"type": "Feature",
				"properties": {},
				"geometry": {"type": "Point", "coordinates": [46.6753, 24.7136]},
			}
		],
	}
)
IN_STOCK_QTY = 4.0
DEFAULT_RATE = 120.0
SALE_RATE = 90.0
TAX_DESCRIPTION = "ZZ Output Tax"
TAX_RATE = 18.0


def commit_pending_payment_after_snapshot(test_case, quotation_name: str):
	test_case.assertIsNone(get_open_gateway_payment_request(quotation_name))
	name = frappe.generate_hash(length=10)
	commit_on_other_connection(
		"""insert into `tabGateway Payment Request` (name, ref_doctype, ref_docname, status)
		values (%s, 'Quotation', %s, 'Pending')""",
		name,
		quotation_name,
	)
	test_case.addCleanup(
		commit_on_other_connection, "delete from `tabGateway Payment Request` where name = %s", name
	)
	test_case.assertIsNone(get_open_gateway_payment_request(quotation_name))


def roll_back_retries_to_a_savepoint(test_case, save_point: str = "deadlock_retry"):
	"""The fixtures live in the test's open transaction, so a retry's rollback stops at a savepoint above them."""
	frappe.db.savepoint(save_point)
	rollback = frappe.db.rollback
	for patcher in (
		patch.object(frappe.db, "rollback", side_effect=lambda: rollback(save_point=save_point)),
		patch("commera.platform.db.time.sleep"),
	):
		patcher.start()
		test_case.addCleanup(patcher.stop)


def deadlock_once_after(function):
	"""Run the real `function`, then lose the first attempt to a concurrent writer, as MariaDB's error 1020 does."""
	calls = []

	def run(*args, **kwargs):
		result = function(*args, **kwargs)
		calls.append(result)
		if len(calls) == 1:
			raise frappe.QueryDeadlockError
		return result

	return Mock(side_effect=run)


def get_carrier_fingerprint(quotation) -> str:
	return get_request_fingerprint(get_rate_request(None, {}, [], get_cart_context(quotation)))


class TestCartCheckout(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		commera_settings = frappe.get_cached_doc("Commera Settings")
		cls.default_price_list = commera_settings.get_default_price_list()
		cls.sale_price_list = commera_settings.get_sale_price_list()
		cls.warehouse = commera_settings.ecommerce_warehouse

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.shopper = self.create_shopper()
		self.discounted_item = self.create_item(sale_rate=SALE_RATE, listed=True)
		self.full_price_item = self.create_item(sale_rate=None, listed=True)

	# -- fixtures ---------------------------------------------------------------------------------

	def create_shopper(self) -> str:
		"""A storefront signup: a Website User holding only the Customer role, so no Account read."""
		email = f"zz-shopper-{frappe.generate_hash(length=8)}@example.com"
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "ZZ Shopper",
				"last_name": "Checkout",
				"send_welcome_email": 0,
				"user_type": "Website User",
			}
		)
		user.append("roles", {"role": "Customer"})
		user.insert(ignore_permissions=True)
		return email

	def create_item(
		self, sale_rate: float | None, stock_qty: float = IN_STOCK_QTY, *, listed: bool = False, **item_fields
	) -> str:
		item_code = f"ZZ-CART-{frappe.generate_hash(length=8)}"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item_code,
				"item_name": "ZZ Cart Item",
				"item_group": frappe.get_all("Item Group", {"is_group": 0}, pluck="name", limit=1)[0],
				"stock_uom": "Nos",
				"is_stock_item": 1,
				**item_fields,
			}
		).insert(ignore_permissions=True)

		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": self.default_price_list,
				"price_list_rate": DEFAULT_RATE,
			}
		).insert(ignore_permissions=True)
		if sale_rate is not None:
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item_code,
					"price_list": self.sale_price_list,
					"price_list_rate": sale_rate,
				}
			).insert(ignore_permissions=True)

		# Bin is how commera.catalog.stock.get_available_stocks reads sellable qty; erpnext creates it the same way.
		frappe.get_doc(
			{
				"doctype": "Bin",
				"item_code": item_code,
				"warehouse": self.warehouse,
				"actual_qty": stock_qty,
			}
		).insert(ignore_permissions=True)
		if listed:
			from commera.tests.test_server_cart import list_item

			list_item(item_code)
		return item_code

	def cart_line(self, item_code: str, qty: float) -> dict:
		return {"item": {"display_name": "ZZ Cart Item"}, "variant": {"item_code": item_code}, "qty": qty}

	def address_payload(self) -> dict:
		return {
			"billing_address": {
				"full_address": "1 Billing Street",
				"city": "Riyadh",
				"country": COUNTRY,
				"phone_number": "+966500000001",
				"email": self.shopper,
				"first_name": "ZZ",
				"last_name": "Shopper",
			},
			"shipping_same_as_billing": True,
		}

	# -- the blocker: every cart write happens in the shopper's own session -------------------------

	def test_shopper_cannot_read_accounts(self):
		"""Guards the tests below: without this the elevated save would be proving nothing."""
		frappe.set_user(self.shopper)
		self.assertFalse(frappe.has_permission("Account", "read"))

	def test_shopper_generates_a_quotation_for_their_cart(self):
		frappe.set_user(self.shopper)

		quotation = generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 2)]})

		self.assertEqual(quotation.docstatus, 0)
		self.assertEqual([(row.item_code, row.qty) for row in quotation.items], [(self.discounted_item, 2)])
		self.assertEqual(quotation.contact_email, self.shopper)

	def test_a_shopper_already_on_file_as_a_customer_starts_a_cart(self):
		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "ZZ Shopper On File",
				"customer_type": "Individual",
				"email_id": self.shopper,
			}
		).insert(ignore_permissions=True)
		frappe.set_user(self.shopper)

		quotation = generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})

		self.assertEqual(quotation.party_name, customer.name)
		self.assertTrue(frappe.db.exists("Portal User", {"parent": customer.name, "user": self.shopper}))

	def test_shopper_saves_their_checkout_address(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})

		update_quotation_address(self.address_payload())

		quotation = get_cart_quotation()
		self.assertTrue(quotation.customer_address)
		self.assertEqual(quotation.shipping_address_name, quotation.customer_address)

	def test_shopper_applies_the_shipping_rule(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})

		apply_shipping_rule()

		self.assertEqual(get_cart_quotation().docstatus, 0)

	def test_the_shopper_session_survives_the_elevated_save(self):
		"""set_user() mutates local.session in place; a restore that round-trips it logs the shopper out."""
		frappe.set_user(self.shopper)
		session_before = frappe.local.session.copy()

		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})

		self.assertEqual(frappe.session.user, self.shopper)
		self.assertEqual(frappe.local.session, session_before)

	def test_the_delivery_option_save_runs_elevated(self):
		"""A cart save left in the shopper's session is refused by ERPNext's own Account and Item reads."""
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})

		users_at_save = []
		unpatched_save = Document.save

		def record_saving_user(document, *args, **kwargs):
			if document.doctype == "Quotation":
				users_at_save.append(frappe.session.user)
			return unpatched_save(document, *args, **kwargs)

		with patch.object(Document, "save", record_saving_user):
			set_delivery_option()

		self.assertTrue(users_at_save, "the cart was never saved")
		self.assertEqual(set(users_at_save), {"Administrator"})

	def stale_cart_snapshot(self):
		snapshot = frappe.get_doc("Quotation", get_cart_quotation().name)
		save_cart_quotation(get_cart_quotation())

		self.assertNotEqual(
			str(snapshot.modified),
			str(frappe.db.get_value("Quotation", snapshot.name, "modified")),
			"the snapshot is not stale, so the test would pass without the lock",
		)
		return snapshot

	def test_a_delivery_option_survives_a_cart_saved_after_its_snapshot(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		snapshot = self.stale_cart_snapshot()
		modified_before = frappe.db.get_value("Quotation", snapshot.name, "modified")

		with patch("commera.api.storefront.browser_checkout.get_cart_quotation", return_value=snapshot):
			set_delivery_option()

		self.assertGreater(frappe.db.get_value("Quotation", snapshot.name, "modified"), modified_before)

	def test_checkout_survives_a_cart_saved_after_its_snapshot(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		update_quotation_address(self.address_payload())
		frappe.db.set_single_value("Commera Settings", "cod_enabled", 1)
		snapshot = self.stale_cart_snapshot()

		with patch("commera.api.storefront.browser_checkout.get_cart_quotation", return_value=snapshot):
			checkout = initiate_checkout_with_mode(COD_PAYMENT_MODE)

		self.assertIn(snapshot.name, checkout["order_url"])

	def test_the_rate_cache_key_holds_still_for_an_unchanged_cart(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		quotation = get_cart_quotation()
		fingerprint = get_carrier_fingerprint(quotation)

		self.assertEqual(fingerprint, get_carrier_fingerprint(quotation))

		quotation.items[0].qty = 2
		self.assertNotEqual(fingerprint, get_carrier_fingerprint(quotation))

	# -- checkout summary -------------------------------------------------------------------------

	def get_output_tax_account(self, company: str) -> str:
		return frappe.db.get_value(
			"Account",
			{"company": company, "root_type": "Liability", "account_type": "", "is_group": 0},
			"name",
		)

	def add_tax_to_cart(self):
		"""An On Net Total tax row, as a GST template leaves on the cart once the address is known."""
		quotation = get_cart_quotation()
		quotation.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"description": TAX_DESCRIPTION,
				"account_head": self.get_output_tax_account(quotation.company),
				"rate": TAX_RATE,
				"included_in_print_rate": 0,
			},
		)
		save_cart_quotation(quotation)

	def set_cod_fee(self, cod_charge: float):
		self.set_commera_settings(
			{"cod_enabled": 1, "cod_charge": cod_charge, "cod_charge_applicable_below": 100000}
		)

	def set_commera_settings(self, values: dict):
		charge_account_head = frappe.db.get_value(
			"Account",
			{"company": get_cart_quotation().company, "root_type": "Income", "is_group": 0},
			"name",
		)
		frappe.db.set_single_value("Commera Settings", {**values, "charge_account_head": charge_account_head})
		frappe.clear_document_cache("Commera Settings", "Commera Settings")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")

	def assert_summary_adds_up(self, summary: dict):
		self.assertAlmostEqual(
			summary["total"],
			summary["subtotal"]
			+ summary["shipping"]
			+ summary["cod_charge"]
			+ sum(tax["amount"] for tax in summary["taxes"])
			- summary["discount_amount"]
			+ summary["rounding_adjustment"],
			places=2,
		)

	def test_the_checkout_summary_names_the_tax_and_adds_up_to_its_total(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 3)]})
		update_quotation_address(self.address_payload())
		self.add_tax_to_cart()

		summary = get_checkout_summary(get_cart_quotation())

		self.assertEqual(summary["subtotal"], 270)
		self.assertEqual(summary["taxes"], [{"description": TAX_DESCRIPTION, "amount": 48.6}])
		self.assert_summary_adds_up(summary)

	def test_a_grand_total_coupon_shows_as_a_discount_the_lines_add_up_to(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 3)]})
		update_quotation_address(self.address_payload())
		self.add_tax_to_cart()
		quotation = get_cart_quotation()
		quotation.apply_discount_on = "Grand Total"
		quotation.discount_amount = 50
		save_cart_quotation(quotation)

		summary = get_checkout_summary(get_cart_quotation())

		self.assertEqual(summary["subtotal"], 270)
		self.assertEqual(summary["discount_amount"], 50)
		self.assertEqual(summary["total"], round(270 + 48.6 + summary["shipping"] - 50))
		self.assert_summary_adds_up(summary)

	def test_the_cod_checkout_total_is_what_the_order_charges(self):
		ensure_fiscal_year()
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 3)]})
		update_quotation_address(self.address_payload())
		self.add_tax_to_cart()
		self.set_cod_fee(49.5)
		summary = get_checkout_summary(get_cart_quotation())["cash_on_delivery"]

		initiate_checkout_with_mode(COD_PAYMENT_MODE)
		order_name = confirm_payment(get_cart_quotation().name, payment_mode=COD_PAYMENT_MODE)["order_name"]

		frappe.set_user("Administrator")
		sales_order = frappe.get_doc("Sales Order", order_name)
		self.assertEqual(summary["cod_charge"], 49.5)
		# Rounding once after the fee, as the order does; rounding the goods first and adding 49.50 lands on .50.
		self.assertEqual(summary["total"], round(270 + 48.6 + summary["shipping"] + 49.5))
		self.assertEqual(summary["total"], sales_order.rounded_total)
		self.assertEqual(
			get_order_charge_lines(sales_order.name, sales_order.shipping_rule)["taxes"],
			[{"description": TAX_DESCRIPTION, "amount": 48.6}],
		)

	def test_confirming_a_cod_order_again_names_the_same_order(self):
		ensure_fiscal_year()
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		update_quotation_address(self.address_payload())
		initiate_checkout_with_mode(COD_PAYMENT_MODE)
		quotation_name = get_cart_quotation().name
		placed = confirm_payment(quotation_name, payment_mode=COD_PAYMENT_MODE)

		confirmed_again = confirm_payment(quotation_name, payment_mode=COD_PAYMENT_MODE)

		self.assertEqual(confirmed_again["order_name"], placed["order_name"])
		self.assertEqual(confirmed_again["order_link"], placed["order_link"])
		self.assertTrue(placed["order_link"])

	def test_cash_on_delivery_refuses_a_total_that_rose_since_checkout(self):
		ensure_fiscal_year()
		discount = frappe.get_doc(
			{
				"doctype": "Commera Discount",
				"title": f"ZZ {frappe.generate_hash(length=6)}",
				"method": "Automatic",
				"discount_type": "Amount Off Order",
				"value_type": "Fixed Amount",
				"value": 5,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.set_value, "Commera Discount", discount.name, "enabled", 0)
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		update_quotation_address(self.address_payload())
		initiate_checkout_with_mode(COD_PAYMENT_MODE)
		self.addCleanup(frappe.cache.delete_value, get_cod_total_key(get_cart_quotation().name))

		frappe.db.set_value("Commera Discount", discount.name, "enabled", 0)
		frappe.clear_document_cache("Commera Discount", discount.name)

		with self.assertRaisesRegex(CheckoutPriceChangedError, "changed to"):
			confirm_payment(get_cart_quotation().name, payment_mode=COD_PAYMENT_MODE)

	def test_a_placed_order_clears_the_codes_and_attributes_from_the_cart(self):
		from commera.tests.test_server_cart import list_item

		ensure_fiscal_year()
		# The server cart syncs only items of a published product.
		list_item(self.discounted_item)
		frappe.set_user(self.shopper)
		cart_sdk.set_cart_attributes({"gift_message": "Happy birthday"})
		sync_server_cart([{"item_code": self.discounted_item, "qty": 1}])
		cart = get_session_cart()
		discount = frappe.get_doc(
			{
				"doctype": "Commera Discount",
				"title": f"ZZ {frappe.generate_hash(length=6)}",
				"discount_type": "Amount Off Order",
				"applies_to": "All Products",
				"value_type": "Fixed Amount",
				"value": 1,
			}
		).insert(ignore_permissions=True)
		code = add_code(discount.name, f"zz{frappe.generate_hash(length=8)}")
		frappe.db.set_value("Commera Cart", cart.name, "discount_codes", code, update_modified=False)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		update_quotation_address(self.address_payload())

		initiate_checkout_with_mode(COD_PAYMENT_MODE)
		confirm_payment(get_cart_quotation().name, payment_mode=COD_PAYMENT_MODE)

		self.assertEqual(
			frappe.db.get_value("Commera Cart", cart.name, ["discount_codes", "attributes", "modified"]),
			(None, None, cart.modified),
		)

	def test_a_pickup_summary_keeps_taxes(self):
		self.set_store_pickup(1)
		warehouse = self.create_pickup_warehouse()
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 3)]})
		self.add_tax_to_cart()

		summary = update_quotation_address(self.pickup_payload(warehouse))["checkout_summary"]

		self.assertEqual(summary["taxes"], [{"description": TAX_DESCRIPTION, "amount": 48.6}])
		self.assertEqual(summary["total"], 270 + 48.6 + summary["rounding_adjustment"])
		self.assertIn(TAX_DESCRIPTION, [row.description for row in get_cart_quotation().taxes])

	def test_switching_from_pickup_back_to_delivery_keeps_the_tax(self):
		self.set_store_pickup(1)
		warehouse = self.create_pickup_warehouse()
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 3)]})
		self.add_tax_to_cart()
		update_quotation_address(self.pickup_payload(warehouse))

		summary = update_quotation_address(self.address_payload())["checkout_summary"]

		self.assertEqual(summary["taxes"], [{"description": TAX_DESCRIPTION, "amount": 48.6}])
		self.assertIn(TAX_DESCRIPTION, [row.description for row in get_cart_quotation().taxes])

	def test_opening_checkout_does_not_rewrite_a_cart_with_a_stale_delivery_option(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 3)]})
		update_quotation_address(self.address_payload())
		quotation = get_cart_quotation()
		quotation.custom_delivery_option = "ZZ Retired Courier"
		quotation.custom_delivery_charge = 40
		save_cart_quotation(quotation)
		before = get_cart_quotation()

		context = frappe._dict()
		get_checkout_context(context)

		after = get_cart_quotation()
		self.assertEqual(after.modified, before.modified)
		self.assertEqual(
			[(row.description, row.tax_amount) for row in after.taxes],
			[(row.description, row.tax_amount) for row in before.taxes],
		)
		self.assertEqual(context.checkout_summary["total"], after.rounded_total or after.grand_total)

	# -- payment bills only what the shopper was shown --------------------------------------------

	def choose_delivery_option(self, amount: float = 50.0):
		self.set_commera_settings({})
		quotation = get_cart_quotation()
		apply_delivery_option(quotation, {"title": "ZZ Express", "amount": amount})
		save_cart_quotation(quotation)

	def delivery_charge_rows(self) -> list[float]:
		return [
			row.tax_amount
			for row in get_cart_quotation().taxes
			if (row.description or "").startswith(DELIVERY_CHARGE_DESCRIPTION)
		]

	def create_payment_request(self, quotation_name: str, status: str) -> str:
		payment_request = frappe.new_doc("Gateway Payment Request")
		payment_request.update(
			{
				"name": frappe.generate_hash(length=10),
				"ref_doctype": "Quotation",
				"ref_docname": quotation_name,
				"status": status,
			}
		)
		# db_insert, not insert(): insert() opens a real gateway session.
		payment_request.db_insert()
		return payment_request.name

	def test_an_address_step_that_lost_a_deadlock_saves_one_address_and_contact(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		contacts = frappe.get_all("Contact Email", filters={"email_id": self.shopper}, pluck="parent")
		roll_back_retries_to_a_savepoint(self)
		save_contact_details = deadlock_once_after(checkout_addresses.save_contact_details)

		with patch("commera.checkout.addresses.save_contact_details", save_contact_details):
			update_quotation_address(self.address_payload())

		self.assertEqual(save_contact_details.call_count, 2)
		quotation = get_cart_quotation()
		self.assertEqual(
			frappe.get_all(
				"Dynamic Link",
				filters={
					"parenttype": "Address",
					"link_doctype": "Customer",
					"link_name": quotation.party_name,
				},
				pluck="parent",
			),
			[quotation.customer_address],
		)
		self.assertEqual(
			frappe.get_all("Contact Email", filters={"email_id": self.shopper}, pluck="parent"), contacts
		)
		self.assertEqual(
			frappe.get_all("Contact Phone", filters={"parent": quotation.contact_person}, pluck="phone"),
			["+966500000001"],
		)

	def prepare_cod_checkout(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		update_quotation_address(self.address_payload())
		self.set_cod_fee(0)

	def quote_express(self, amount: float = 50.0):
		return patch.multiple(
			"commera.checkout.delivery",
			has_delivery_options=Mock(return_value=True),
			get_quoted_options=Mock(return_value=[{"title": "ZZ Express", "amount": amount}]),
		)

	def test_a_changed_cart_drops_the_delivery_option_priced_for_the_old_one(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		self.choose_delivery_option()
		self.assertEqual(self.delivery_charge_rows(), [50.0])

		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 3)]})

		self.assertFalse(get_cart_quotation().custom_delivery_option)
		self.assertEqual(self.delivery_charge_rows(), [])

	def test_opening_checkout_drops_the_last_delivery_option(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		self.choose_delivery_option()

		apply_shipping_rule()

		self.assertFalse(get_cart_quotation().custom_delivery_option)
		self.assertEqual(self.delivery_charge_rows(), [])

	def test_opening_checkout_leaves_a_cart_with_an_open_payment_alone(self):
		frappe.set_user(self.shopper)
		quotation = generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		self.choose_delivery_option()
		pending_request = self.create_payment_request(quotation.name, "Pending")

		apply_shipping_rule()
		get_checkout_context(frappe._dict())

		self.assertEqual(get_cart_quotation().custom_delivery_option, "ZZ Express")
		self.assertEqual(self.delivery_charge_rows(), [50.0])
		self.assertEqual(frappe.db.get_value("Gateway Payment Request", pending_request, "status"), "Pending")

	def test_opening_checkout_keeps_delivery_when_payment_committed_after_snapshot(self):
		self.prepare_cod_checkout()
		self.choose_delivery_option()
		quotation = get_cart_quotation()
		commit_pending_payment_after_snapshot(self, quotation.name)

		apply_shipping_rule()

		self.assertEqual(quotation.reload().custom_delivery_option, "ZZ Express")
		self.assertEqual(self.delivery_charge_rows(), [50.0])

	def test_payment_refuses_a_delivery_option_the_shopper_was_not_shown(self):
		self.prepare_cod_checkout()
		self.choose_delivery_option()

		with self.assertRaises(CheckoutPriceChangedError) as raised:
			initiate_checkout_with_mode(COD_PAYMENT_MODE, delivery_option=None)

		self.assertIn("delivery option has changed", str(raised.exception))
		self.assertEqual(self.delivery_charge_rows(), [50.0])

	def test_payment_accepts_the_delivery_option_the_shopper_was_shown(self):
		self.prepare_cod_checkout()
		self.choose_delivery_option()

		with self.quote_express():
			checkout = initiate_checkout_with_mode(COD_PAYMENT_MODE, delivery_option="ZZ Express")

		self.assertIn("payment_mode=COD", checkout["order_url"])

	def test_a_rate_that_needs_a_phone_is_refused_without_one(self):
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		update_quotation_address(self.address_payload())
		quotation = get_cart_quotation()
		address = quotation.shipping_address_name or quotation.customer_address
		frappe.db.set_value("Address", address, "phone", "")
		frappe.db.set_value("Quotation", quotation.name, "contact_mobile", "")
		options = [{"title": "ZZ Courier", "amount": 10.0, "phone_required": True}]

		with (
			patch("commera.checkout.delivery.get_quoted_options", return_value=options),
			self.assertRaisesRegex(frappe.ValidationError, "needs a phone number"),
		):
			set_delivery_option("ZZ Courier")

	def test_payment_refuses_a_total_the_shopper_was_not_shown(self):
		self.prepare_cod_checkout()
		self.choose_delivery_option()
		shown_total = get_checkout_summary(get_cart_quotation())["cash_on_delivery"]["total"]

		with self.quote_express(amount=80.0), self.assertRaises(CheckoutPriceChangedError) as raised:
			initiate_checkout_with_mode(
				COD_PAYMENT_MODE, delivery_option="ZZ Express", expected_total=shown_total
			)

		self.assertIn("order total has changed", str(raised.exception))

	def test_payment_accepts_the_total_the_shopper_was_shown(self):
		self.prepare_cod_checkout()
		self.set_cod_fee(49.5)
		self.choose_delivery_option()
		shown_total = get_checkout_summary(get_cart_quotation())["cash_on_delivery"]["total"]

		with self.quote_express():
			checkout = initiate_checkout_with_mode(
				COD_PAYMENT_MODE, delivery_option="ZZ Express", expected_total=shown_total
			)

		self.assertIn("payment_mode=COD", checkout["order_url"])

	def test_a_paid_cart_is_refused_without_touching_its_pending_session(self):
		frappe.set_user(self.shopper)
		quotation = generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		frappe.set_user("Administrator")
		self.create_payment_request(quotation.name, "Paid")
		pending_request = self.create_payment_request(quotation.name, "Pending")

		with self.assertRaises(frappe.ValidationError) as raised:
			validate_cart_is_not_in_checkout(quotation.name)

		self.assertIn("already been paid", str(raised.exception))
		self.assertEqual(frappe.db.get_value("Gateway Payment Request", pending_request, "status"), "Pending")

	def test_every_open_payment_session_on_the_cart_is_released(self):
		frappe.set_user(self.shopper)
		quotation = generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		double_click = [self.create_payment_request(quotation.name, "Pending") for _ in range(2)]

		def release(payment_request):
			payment_request.db_set("status", "Cancelled")
			return True

		with patch(
			"commera.commera_payment_gateways.doctype.gateway_payment_request.gateway_payment_request"
			".GatewayPaymentRequest.release_if_unpaid",
			release,
		):
			validate_cart_is_not_in_checkout(quotation.name)

		statuses = frappe.get_all(
			"Gateway Payment Request", filters={"name": ("in", double_click)}, pluck="status"
		)
		self.assertEqual(statuses, ["Cancelled", "Cancelled"])

	# -- stock ------------------------------------------------------------------------------------

	def test_a_cart_beyond_available_stock_is_refused(self):
		frappe.set_user(self.shopper)

		with self.assertRaises(frappe.ValidationError):
			generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 9999)]})

		self.assertFalse(frappe.get_all("Quotation", {"contact_email": self.shopper, "docstatus": 0}))

	def test_checkout_refuses_a_quantity_below_one_or_a_part_unit(self):
		"""A negative line used to take its price off the total the card was charged."""
		frappe.set_user(self.shopper)
		for qty in (-1, 0, 1.5):
			with self.subTest(qty=qty), self.assertRaises(frappe.ValidationError):
				generate_quotation_for_cart(
					{
						"items": [
							self.cart_line(self.discounted_item, 1),
							self.cart_line(self.full_price_item, qty),
						]
					}
				)

	def test_payment_and_cod_placement_refuse_invalid_quantities_in_a_saved_cart(self):
		self.prepare_cod_checkout()
		quotation = get_cart_quotation()

		for qty in (-1, 0, 1.5):
			with self.subTest(qty=qty):
				quotation.items[0].db_set("qty", qty)
				with self.assertRaisesRegex(frappe.ValidationError, "Please review your cart"):
					initiate_checkout_with_mode("Stripe")
				with self.assertRaisesRegex(frappe.ValidationError, "Please review your cart"):
					confirm_payment(quotation.name, payment_mode=COD_PAYMENT_MODE)

	def test_the_cart_detail_refuses_more_lines_than_a_cart_holds(self):
		"""Guests call it, and it priced every submitted line with a query of its own."""
		lines = [self.cart_line(self.discounted_item, 1) for _ in range(MAX_CART_LINES + 1)]
		with self.assertRaises(frappe.ValidationError):
			get_detail_for_cart_items(lines)

	def test_a_cart_within_available_stock_is_accepted(self):
		frappe.set_user(self.shopper)
		validate_stock_available([self.cart_line(self.discounted_item, IN_STOCK_QTY)])

		self.assertEqual(get_stock_shortfalls([self.cart_line(self.discounted_item, IN_STOCK_QTY)]), [])

	def test_server_added_lines_count_toward_demand_but_not_the_browser_limit(self):
		lines = [self.cart_line(self.discounted_item, 1) for _ in range(MAX_CART_LINES + 1)]
		with self.assertRaises(frappe.ValidationError):
			get_stock_shortfalls(lines)
		self.assertEqual(
			get_stock_shortfalls(lines, from_quotation=True),
			[f"ZZ Cart Variant - S - Requested: {len(lines)}, In Stock: 4"],
		)

	def test_separate_lines_of_one_sku_share_one_stock_limit(self):
		lines = [self.cart_line(self.discounted_item, qty) for qty in (3, 2)]
		self.assertEqual(get_stock_shortfalls(lines), ["ZZ Cart Variant - S - Requested: 5, In Stock: 4"])

	def test_the_shortfall_names_the_item_and_both_quantities(self):
		shortfalls = get_stock_shortfalls([self.cart_line(self.discounted_item, 9)])

		self.assertEqual(shortfalls, ["ZZ Cart Variant - S - Requested: 9, In Stock: 4"])

	def test_a_stock_item_with_no_stock_is_unavailable(self):
		item_code = self.create_item(sale_rate=None, stock_qty=0)

		self.assertEqual(
			get_available_stocks([item_code], self.warehouse)[item_code],
			{"stock_qty": 0, "in_stock": 0, "unlimited": 0},
		)

	def test_a_drop_ship_item_is_available_with_no_stock(self):
		item_code = self.create_item(sale_rate=None, stock_qty=0, delivered_by_supplier=1)

		self.assertEqual(
			get_available_stocks([item_code], self.warehouse)[item_code],
			{"stock_qty": 0, "in_stock": 1, "unlimited": 1},
		)

	def test_a_non_stock_item_is_available_with_no_bin(self):
		item_code = self.create_item(sale_rate=None, is_stock_item=0)
		frappe.db.delete("Bin", {"item_code": item_code})

		self.assertEqual(
			get_available_stocks([item_code], self.warehouse)[item_code],
			{"stock_qty": 0, "in_stock": 1, "unlimited": 1},
		)

	def test_checkout_accepts_a_drop_ship_item_with_no_stock(self):
		item_code = self.create_item(sale_rate=None, stock_qty=0, listed=True, delivered_by_supplier=1)
		frappe.set_user(self.shopper)

		quotation = generate_quotation_for_cart({"items": [self.cart_line(item_code, 3)]})

		self.assertEqual([(row.item_code, row.qty) for row in quotation.items], [(item_code, 3)])
		self.assertEqual(get_stock_shortfalls([self.cart_line(item_code, 3)]), [])

	def test_the_cart_does_not_cap_a_drop_ship_item(self):
		item_code = self.create_item(sale_rate=None, stock_qty=0, delivered_by_supplier=1)

		detail = get_detail_for_cart_items([self.cart_line(item_code, 1)])

		self.assertIsNone(detail["stock_data"][item_code]["stock"])

	# -- pricing ----------------------------------------------------------------------------------

	def test_an_item_with_no_sale_row_falls_back_to_the_default_price(self):
		detail = get_detail_for_cart_items([self.cart_line(self.full_price_item, 1)])

		self.assertEqual(detail["stock_data"][self.full_price_item]["sale_price"], DEFAULT_RATE)
		self.assertEqual(detail["stock_data"][self.full_price_item]["default_price"], DEFAULT_RATE)

	def test_an_item_with_a_sale_row_keeps_its_sale_price(self):
		detail = get_detail_for_cart_items([self.cart_line(self.discounted_item, 1)])

		self.assertEqual(detail["stock_data"][self.discounted_item]["sale_price"], SALE_RATE)
		self.assertEqual(detail["stock_data"][self.discounted_item]["default_price"], DEFAULT_RATE)

	# -- store pickup -----------------------------------------------------------------------------

	def set_store_pickup(self, enabled: int):
		frappe.db.set_single_value("Commera Settings", "store_pickup_enabled", enabled)
		# A rolled-back Single stays in Redis and would leak the switch into later tests.
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")

	def create_pickup_warehouse(self, allow_pickup: int = 1, with_address: bool = True) -> str:
		company = frappe.db.get_value("Warehouse", self.warehouse, "company")
		warehouse = frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": f"ZZ Pickup {frappe.generate_hash(length=6)}",
				"company": company,
				"custom_store_pickup": allow_pickup,
			}
		).insert(ignore_permissions=True)
		if with_address:
			self.create_shop_address(warehouse.name)
		return warehouse.name

	def create_shop_address(
		self, warehouse: str, title: str = "ZZ Pickup Counter", location: str = ""
	) -> str:
		address = frappe.new_doc("Address")
		address.update(
			{
				"address_title": title,
				"address_type": "Shop",
				"address_line1": "1 Pickup Street",
				"city": "Riyadh",
				"country": COUNTRY,
				"custom_store_location": location,
			}
		)
		address.append("links", {"link_doctype": "Warehouse", "link_name": warehouse})
		return address.insert(ignore_permissions=True).name

	def pickup_payload(self, warehouse: str) -> dict:
		return {"is_store_pickup": True, "store_pickup_warehouse": warehouse}

	def test_store_pickup_is_off_on_a_fresh_install(self):
		field = frappe.get_meta("Commera Settings").get_field("store_pickup_enabled")

		self.assertEqual(field.default, "0")

	def test_pickup_is_refused_while_store_pickup_is_off(self):
		self.set_store_pickup(0)
		warehouse = self.create_pickup_warehouse()
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})

		with self.assertRaises(frappe.ValidationError):
			update_quotation_address(self.pickup_payload(warehouse))

		self.assertFalse(get_cart_quotation().custom_is_store_pickup)

	def test_pickup_is_refused_at_a_warehouse_not_allowed_for_pickup(self):
		self.set_store_pickup(1)
		warehouse = self.create_pickup_warehouse(allow_pickup=0)
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})

		with self.assertRaises(frappe.ValidationError):
			update_quotation_address(self.pickup_payload(warehouse))

	def test_pickup_is_refused_at_a_warehouse_without_a_shop_address(self):
		self.set_store_pickup(1)
		warehouse = self.create_pickup_warehouse(with_address=False)
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})

		with self.assertRaises(frappe.ValidationError):
			update_quotation_address(self.pickup_payload(warehouse))

	def test_checkout_offers_only_pickup_warehouses_with_a_shop_address(self):
		with_address = self.create_pickup_warehouse()
		without_address = self.create_pickup_warehouse(with_address=False)

		offered = {option["warehouse_name"] for option in get_store_pickup_addresses()}

		self.assertIn(with_address, offered)
		self.assertNotIn(without_address, offered)

	def test_checkout_links_directions_to_the_pin(self):
		warehouse = self.create_pickup_warehouse(with_address=False)
		self.create_shop_address(warehouse, location=PIN_GEOJSON)

		option = next(
			option for option in get_store_pickup_addresses() if option["warehouse_name"] == warehouse
		)

		self.assertEqual(
			option["directions_url"], "https://www.google.com/maps/dir/?api=1&destination=24.7136,46.6753"
		)

	def test_the_most_recently_changed_shop_address_is_the_pickup_address(self):
		warehouse = self.create_pickup_warehouse(with_address=False)
		older = self.create_shop_address(warehouse, title="ZZ Older Counter")
		newer = self.create_shop_address(warehouse, title="ZZ Newer Counter")
		frappe.db.set_value("Address", older, "modified", "2020-01-01 00:00:00", update_modified=False)

		self.assertEqual(get_pickup_addresses([warehouse])[warehouse].name, newer)

	def test_shopper_picks_up_from_an_allowed_warehouse(self):
		self.set_store_pickup(1)
		warehouse = self.create_pickup_warehouse()
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})

		update_quotation_address(self.pickup_payload(warehouse))

		quotation = get_cart_quotation()
		self.assertTrue(quotation.custom_is_store_pickup)
		self.assertEqual(quotation.custom_store, warehouse)

	def test_a_pickup_cart_cannot_pay_once_store_pickup_is_switched_off(self):
		self.set_store_pickup(1)
		warehouse = self.create_pickup_warehouse()
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		update_quotation_address(self.pickup_payload(warehouse))

		self.set_store_pickup(0)

		with self.assertRaises(frappe.ValidationError):
			update_delivery_charges(get_cart_quotation())

	def test_cod_confirmation_requires_an_active_cod_approval(self):
		ensure_fiscal_year()
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		update_quotation_address(self.address_payload())
		quotation_name = get_cart_quotation().name
		frappe.cache.delete_value(get_cod_total_key(quotation_name))

		with self.assertRaises(CheckoutPriceChangedError):
			confirm_payment(quotation_name, payment_mode=COD_PAYMENT_MODE)

		self.assertEqual(frappe.db.get_value("Quotation", quotation_name, "docstatus"), 0)
		self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": quotation_name}))

	def test_cod_confirmation_refuses_non_cart_and_guest_quotations_for_signed_in_shoppers(self):
		ensure_fiscal_year()
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0})
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		update_quotation_address(self.address_payload())
		initiate_checkout_with_mode(COD_PAYMENT_MODE)
		quotation_name = get_cart_quotation().name
		self.addCleanup(frappe.cache.delete_value, get_cod_total_key(quotation_name))

		frappe.db.set_value("Quotation", quotation_name, "order_type", "Sales", update_modified=False)
		with self.assertRaises(frappe.PermissionError):
			confirm_payment(quotation_name, payment_mode=COD_PAYMENT_MODE)

		frappe.db.set_value(
			"Quotation",
			quotation_name,
			{"order_type": "Shopping Cart", "custom_guest_cart_key": "guest-cart-hash-value"},
			update_modified=False,
		)
		with self.assertRaises(frappe.PermissionError):
			confirm_payment(quotation_name, payment_mode=COD_PAYMENT_MODE)

		frappe.db.set_value(
			"Quotation",
			quotation_name,
			{"custom_guest_cart_key": None, "valid_till": "2020-01-01"},
			update_modified=False,
		)
		with self.assertRaises(frappe.ValidationError):
			confirm_payment(quotation_name, payment_mode=COD_PAYMENT_MODE)

	def test_cod_confirmation_refuses_new_orders_when_storefront_is_unpublished(self):
		from commera.storefront.cache import bump_shop

		ensure_fiscal_year()
		self.set_commera_settings({"cod_enabled": 1, "cod_charge": 0, "storefront_published": 1})
		bump_shop()
		self.addCleanup(bump_shop)
		frappe.set_user(self.shopper)
		generate_quotation_for_cart({"items": [self.cart_line(self.discounted_item, 1)]})
		update_quotation_address(self.address_payload())
		initiate_checkout_with_mode(COD_PAYMENT_MODE)
		quotation_name = get_cart_quotation().name
		self.addCleanup(frappe.cache.delete_value, get_cod_total_key(quotation_name))

		frappe.set_user("Administrator")
		self.set_commera_settings({"storefront_published": 0})
		bump_shop()

		frappe.set_user(self.shopper)
		with self.assertRaises(frappe.PermissionError):
			confirm_payment(quotation_name, payment_mode=COD_PAYMENT_MODE)
		self.assertEqual(frappe.db.get_value("Quotation", quotation_name, "docstatus"), 0)

		# An already-placed order still resolves while the store is private.
		frappe.set_user("Administrator")
		self.set_commera_settings({"storefront_published": 1})
		bump_shop()
		frappe.set_user(self.shopper)
		placed = confirm_payment(quotation_name, payment_mode=COD_PAYMENT_MODE)

		frappe.set_user("Administrator")
		self.set_commera_settings({"storefront_published": 0})
		bump_shop()
		frappe.set_user(self.shopper)
		self.assertEqual(
			confirm_payment(quotation_name, payment_mode=COD_PAYMENT_MODE)["order_name"],
			placed["order_name"],
		)


class TestCartGuestAccess(IntegrationTestCase):
	def test_a_guest_cart_can_price_check_and_resize_its_lines(self):
		"""The legacy cart calls all three before sign-in; a size switch used to fail with a 403."""
		for method in (get_detail_for_cart_items, validate_cart_stock, update_variant):
			with self.subTest(method=method.__name__):
				self.assertIn(method, frappe.guest_methods)
