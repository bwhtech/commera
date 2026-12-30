"""What the buyer approved: the checkout version, and the total that cash on delivery must keep."""

import frappe
from frappe import _
from frappe.utils.data import cint, flt, fmt_money, sha256_hash

from commera.checkout.charges import get_charge_amount
from commera.checkout.refusals import CheckoutPriceChangedError
from commera.checkout.totals import get_payable_total
from commera.commera.doctype.commera_cart.commera_cart import parse_attributes
from commera.gift_cards.allocations import get_gift_card_allocations, get_gift_card_amount
from commera.gift_cards.ledger import get_currency_precision
from commera.taxes.business import NAME_FIELD as BILLING_NAME_FIELD
from commera.taxes.business import TAX_ID_FIELD as BILLING_TAX_ID_FIELD

COD_TOTAL_TTL_SECONDS = 24 * 60 * 60
REVIEWED_CHECKOUT_FIELD = "custom_reviewed_checkout"
REVIEWED_TOTAL_FIELD = "custom_reviewed_total"
VERSIONED_ADDRESS_FIELDS = ("address_line1", "address_line2", "city", "state", "pincode", "country", "phone")


def get_cod_total_key(quotation_name: str) -> str:
	return f"commera:cod_total:{quotation_name}"


def get_checkout_version(quotation, addresses: dict | None = None) -> str:
	"""A digest of what the buyer approves: lines, contact, addresses, pickup or delivery, and total."""
	if addresses is None:
		address_names = [
			name for name in (quotation.customer_address, quotation.shipping_address_name) if name
		]
		addresses = {}
		if address_names:
			addresses = {
				address.name: address
				for address in frappe.get_all(
					"Address",
					filters={"name": ("in", address_names)},
					fields=["name", *VERSIONED_ADDRESS_FIELDS],
				)
			}
	else:
		addresses = {
			name: frappe._dict({k: addr.get(k) for k in ("name", *VERSIONED_ADDRESS_FIELDS)})
			for name, addr in addresses.items()
		}
	content = {
		"lines": [
			(row.item_code, flt(row.qty), flt(row.rate), parse_attributes(row.get("custom_line_attributes")))
			for row in quotation.items
		],
		"attributes": parse_attributes(quotation.get("custom_cart_attributes")),
		"currency": quotation.currency,
		"email": quotation.contact_email,
		"billing_address": addresses.get(quotation.customer_address),
		"shipping_address": addresses.get(quotation.shipping_address_name),
		"pickup": (cint(quotation.custom_is_store_pickup), quotation.custom_store),
		"delivery_option": quotation.custom_delivery_option,
		"billing_identity": (quotation.get(BILLING_NAME_FIELD), quotation.get(BILLING_TAX_ID_FIELD)),
		"total": flt(quotation.grand_total),
	}
	if quotation.get("commera_b2b_po_no"):
		content["po_no"] = quotation.commera_b2b_po_no
	gift_card_allocations = get_gift_card_allocations(quotation)
	gift_card_amount = get_gift_card_amount(quotation)
	if gift_card_allocations or gift_card_amount:
		precision = get_currency_precision(quotation.currency)
		content["gift_card_allocations"] = [
			(row.get("gift_card"), flt(row.get("amount"), precision)) for row in gift_card_allocations
		]
		content["gift_card_amount"] = flt(gift_card_amount, precision)
	return sha256_hash(frappe.as_json(content))


def validate_checkout_version(quotation, expected_version: str | None):
	if expected_version is not None and expected_version != get_checkout_version(quotation):
		frappe.throw(
			_("Your checkout has changed. Please review it before placing your order."),
			title=_("Checkout Changed"),
			exc=CheckoutPriceChangedError,
		)


def save_cod_review(quotation_name: str, reviewed_total: float | None, *, quotation=None):
	"""Every cash on delivery start writes it, so an ordinary start (None) clears an earlier agent's review."""
	reviewed_version = None
	if reviewed_total is not None:
		reviewed_version = get_checkout_version(quotation or frappe.get_doc("Quotation", quotation_name))
	frappe.db.set_value(
		"Quotation",
		quotation_name,
		{REVIEWED_CHECKOUT_FIELD: reviewed_version, REVIEWED_TOTAL_FIELD: flt(reviewed_total)},
		update_modified=False,
	)


def validate_reviewed_checkout(quotation):
	"""Cash on delivery an agent started from a reviewed checkout must still be that checkout."""
	reviewed_version = quotation.get(REVIEWED_CHECKOUT_FIELD)
	if reviewed_version and reviewed_version != get_checkout_version(quotation):
		frappe.throw(
			_("Your checkout has changed. Please review it before placing your order."),
			title=_("Checkout Changed"),
			exc=CheckoutPriceChangedError,
		)


def validate_cod_total(quotation):
	# Placement re-prices for cash on delivery; a discount that ran out since checkout must not raise it quietly.
	confirmed_total = get_confirmed_cod_total(quotation)
	if confirmed_total is None:
		return
	total = get_charge_amount(quotation)
	precision = quotation.precision("grand_total")
	if flt(confirmed_total, precision) == flt(total, precision):
		return
	frappe.throw(
		_("Your order total has changed to {0}. Please review it before placing your order.").format(
			fmt_money(total, currency=quotation.currency)
		),
		title=_("Order Total Changed"),
		exc=CheckoutPriceChangedError,
	)


def get_confirmed_cod_total(quotation) -> float | None:
	"""A reviewed checkout keeps its total on the quotation, so a lost cache key cannot skip the check."""
	if quotation.get(REVIEWED_CHECKOUT_FIELD):
		return flt(quotation.get(REVIEWED_TOTAL_FIELD))
	return frappe.cache.get_value(get_cod_total_key(quotation.name))


def validate_expected_total(quotation, payment_mode: str, expected_total: float | None):
	# A re-quote past the rates cache, or a flat rule edited meanwhile, must not bill a figure never shown.
	if expected_total is None:
		return

	payable_total = get_payable_total(quotation, payment_mode)
	precision = quotation.precision("grand_total")
	if flt(expected_total, precision) == flt(payable_total, precision):
		return

	frappe.throw(
		_("Your order total has changed to {0}. Please review it before placing your order.").format(
			fmt_money(payable_total, currency=quotation.currency)
		),
		title=_("Order Total Changed"),
		exc=CheckoutPriceChangedError,
	)
