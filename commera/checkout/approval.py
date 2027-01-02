"""What the buyer approved: the checkout version, and the total that cash on delivery must keep."""

from functools import partial

import frappe
from frappe.utils.data import cint, flt, sha256_hash

from commera.checkout.charges import get_charge_amount
from commera.checkout.refusals import refuse_changed_checkout, refuse_changed_total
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
		refuse_changed_checkout()


def approve_cod(quotation, total: float, version: str | None = None):
	"""Cash on delivery then places the order only at this total and, when the buyer reviewed one, at this
	version. The cache key limits how long the approval lasts."""
	save_approved_version(quotation, version, total if version else 0)
	frappe.cache.set_value(get_cod_total_key(quotation.name), total, expires_in_sec=COD_TOTAL_TTL_SECONDS)


def withdraw_cod_approval(quotation):
	"""A cart edit or gateway start must not revive an earlier cash on delivery approval."""
	if not quotation.is_new():
		frappe.cache.delete_value(get_cod_total_key(quotation.name))
	if quotation.get(REVIEWED_CHECKOUT_FIELD):
		save_approved_version(quotation, None, 0)


def save_approved_version(quotation, version: str | None, total: float):
	values = {REVIEWED_CHECKOUT_FIELD: version, REVIEWED_TOTAL_FIELD: flt(total)}
	frappe.db.set_value("Quotation", quotation.name, values, update_modified=False)
	quotation.update(values)


def close_cod_approval(quotation):
	# After commit: a deadlock retry rolls this placement back and checks the confirmed total again.
	frappe.db.after_commit.add(partial(frappe.cache.delete_value, get_cod_total_key(quotation.name)))


def is_cod_approved(quotation_name: str) -> bool:
	"""A reviewed start keeps its version on the quotation, so a lost cache key still finds cash on delivery."""
	if frappe.cache.get_value(get_cod_total_key(quotation_name)) is not None:
		return True
	return bool(frappe.db.get_value("Quotation", quotation_name, REVIEWED_CHECKOUT_FIELD))


def validate_live_cod_approval(quotation, version: str):
	"""Refuse an approval that is missing, expired, or given for another version."""
	is_live = frappe.cache.get_value(get_cod_total_key(quotation.name), expires=True) is not None
	if not is_live or quotation.get(REVIEWED_CHECKOUT_FIELD) != version:
		refuse_changed_checkout()


def validate_reviewed_checkout(quotation):
	"""Cash on delivery an agent started from a reviewed checkout must still be that checkout."""
	if reviewed_version := quotation.get(REVIEWED_CHECKOUT_FIELD):
		validate_checkout_version(quotation, reviewed_version)


def validate_cod_total(quotation):
	# Placement re-prices for cash on delivery; require a live approval and keep its total.
	approved_total = get_approved_cod_total(quotation)
	if approved_total is None:
		refuse_changed_checkout()
	validate_same_total(quotation, approved_total, get_charge_amount(quotation))


def get_approved_cod_total(quotation) -> float | None:
	"""A reviewed checkout keeps its total on the quotation, so a lost cache key cannot skip the check."""
	if quotation.get(REVIEWED_CHECKOUT_FIELD):
		return flt(quotation.get(REVIEWED_TOTAL_FIELD))
	return frappe.cache.get_value(get_cod_total_key(quotation.name), expires=True)


def validate_expected_total(quotation, payment_mode: str, expected_total: float | None):
	# A re-quote past the rates cache, or a flat rule edited meanwhile, must not bill a figure never shown.
	if expected_total is not None:
		validate_same_total(quotation, expected_total, get_payable_total(quotation, payment_mode))


def validate_same_total(quotation, approved_total: float, total: float):
	precision = quotation.precision("grand_total")
	if flt(approved_total, precision) != flt(total, precision):
		refuse_changed_total(total, quotation.currency)
