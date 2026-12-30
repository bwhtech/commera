"""Reprices a cart in one order: delivery, shipping rule, plugin fees, then gift cards."""

import frappe
from frappe import _
from frappe.utils.data import flt

from commera.checkout.charges import (
	add_cod_charge,
	apply_plugin_fees,
	clear_pickup_charges,
	get_charge_amount,
	get_cod_charge,
	keep_shipping_rule_last,
	remove_delivery_charge_row,
	remove_shipping_rule_row,
	set_delivery_charge_row,
)
from commera.checkout.cod import is_cod
from commera.checkout.delivery import get_repriced_option
from commera.checkout.refusals import CheckoutPriceChangedError
from commera.checkout.summary import get_charge_summary
from commera.discounts.selection import get_candidates, get_discount_codes
from commera.discounts.shipping import apply_shipping_discounts, set_shipping_discount
from commera.gift_cards.allocations import get_amount_due
from commera.gift_cards.checkout import is_digital_only_doc
from commera.gift_cards.redemption import allocate_gift_cards_on_quotation
from commera.plugins.hooks import get_handlers
from commera.shipping.coverage import ships_to_address


def apply_delivery_option(quotation, option: dict, *, recalculate: bool = True):
	quotation.custom_delivery_option = option["title"]
	quotation.custom_delivery_charge = flt(option["amount"])
	quotation.custom_shipping_provider = option.get("provider")
	quotation.custom_shipping_service_code = option.get("service_code")
	set_shipping_discount(quotation, option)
	set_delivery_charge_row(quotation, flt(option["amount"]), option["title"], recalculate=recalculate)
	apply_plugin_fees(quotation)
	allocate_gift_cards_on_quotation(quotation)


def reprice_shipping_discount(quotation):
	# The option was priced on a prepaid cart; re-price it for the payment mode.
	if not quotation.custom_delivery_option:
		return
	option = {
		"title": quotation.custom_delivery_option,
		"amount": flt(quotation.custom_delivery_charge) + flt(quotation.custom_shipping_discount),
		"provider": quotation.custom_shipping_provider,
		"service_code": quotation.custom_shipping_service_code,
	}
	apply_delivery_option(quotation, apply_shipping_discounts(quotation, [option])[0])


def clear_delivery_option(quotation, *, recalculate: bool = True):
	quotation.custom_delivery_option = None
	quotation.custom_delivery_charge = 0
	quotation.custom_shipping_provider = None
	quotation.custom_shipping_service_code = None
	set_shipping_discount(quotation, None)
	remove_delivery_charge_row(quotation)
	drop_undeliverable_shipping_rule(quotation)
	if recalculate:
		quotation.calculate_taxes_and_totals()


def set_charges(quotation, *, recalculate: bool = True):
	if is_digital_only_doc(quotation):
		clear_delivery_option(quotation, recalculate=False)
		remove_shipping_rule_row(quotation)
		quotation.shipping_rule = None
		if recalculate:
			quotation.calculate_taxes_and_totals()
		apply_plugin_fees(quotation)
		from commera.gift_cards.redemption import allocate_gift_cards_on_quotation

		allocate_gift_cards_on_quotation(quotation)
		return

	shipping_rule = frappe.get_cached_value("Commera Settings", "Commera Settings", "shipping_rule")
	if shipping_rule:
		remove_shipping_rule_row(quotation)
		# Left off where it does not deliver, so the cart still saves: payment then refuses the cart.
		quotation.shipping_rule = shipping_rule if ships_to_address(quotation, shipping_rule) else None
		keep_shipping_rule_last(quotation)
		if recalculate:
			quotation.calculate_taxes_and_totals()
	apply_plugin_fees(quotation)
	allocate_gift_cards_on_quotation(quotation)


def get_charged_preview(quotation):
	"""An unsaved copy carrying the delivery charge payment will apply, which a saved cart may lack."""
	if (
		getattr(quotation.flags, "commera_charges_fresh", False)
		or quotation.custom_is_store_pickup
		or quotation.custom_delivery_option
	):
		return quotation

	shipping_rule = frappe.get_cached_value("Commera Settings", "Commera Settings", "shipping_rule")
	if not shipping_rule and not quotation.shipping_rule and not get_handlers("commera_hooks", "cart_fees"):
		return quotation
	preview = frappe.get_doc(quotation.as_dict())
	set_charges(preview)
	return preview


def get_priced_checkout_summary(quotation) -> dict:
	"""Show the delivery charges payment applies without writing the cart."""
	preview = get_charged_preview(quotation)
	return _get_checkout_summary(preview, is_copy=(preview is not quotation))


def get_checkout_summary(quotation) -> dict:
	"""The charges payment will apply, priced on an unsaved copy so showing them never rewrites the cart."""
	return _get_checkout_summary(quotation, is_copy=False)


def reprice_selected_option(quotation) -> bool:
	"""Re-apply the stored delivery option to the cart, as it stands now.

	Returns whether an option was applied, so the caller can fall back to the flat Shipping Rule.
	"""
	if not quotation.custom_delivery_option:
		return False
	option = get_repriced_option(quotation)
	if not option:
		frappe.throw(
			_("Your delivery option is no longer available. Please choose another one."),
			title=_("Delivery Option Changed"),
			exc=CheckoutPriceChangedError,
		)
	apply_delivery_option(quotation, option)
	return True


def get_delivery_summary(quotation) -> dict:
	return {
		"delivery_option": quotation.custom_delivery_option,
		"delivery_charge": flt(quotation.custom_delivery_charge),
		"grand_total": get_charge_amount(quotation),
		"currency": quotation.currency,
		"checkout_summary": get_priced_checkout_summary(quotation),
	}


def drop_undeliverable_shipping_rule(quotation):
	"""A new address can be outside the rule's countries, and ERPNext's Shipping Rule throws on every
	recalculation then. Checkout refuses payment instead: see is_delivery_unavailable."""
	if quotation.shipping_rule and not ships_to_address(quotation, quotation.shipping_rule):
		remove_shipping_rule_row(quotation)
		quotation.shipping_rule = None


def has_payment_conditioned_discounts(quotation) -> bool:
	return any((s.discount.payment_condition or "Any") != "Any" for s in get_candidates(quotation))


def _get_checkout_summary(quotation, *, is_copy: bool = False) -> dict:
	preview = quotation

	def ensure_copy():
		nonlocal preview, is_copy
		if not is_copy:
			preview = frappe.get_doc(preview.as_dict())
			is_copy = True

	if preview.custom_is_store_pickup:
		ensure_copy()
		clear_pickup_charges(preview)
	summary = get_charge_summary(preview)

	# A prepaid-only discount drops off, and a cash-on-delivery one comes on, before the fee is judged.
	payment_conditioned = has_payment_conditioned_discounts(preview)
	if payment_conditioned:
		from commera.discounts.pricing import refresh_code_discounts

		ensure_copy()
		preview.flags.commera_payment_kind = "cod"
		reprice_shipping_discount(preview)
		refresh_code_discounts(preview)
	cod_charge = get_cod_charge(preview)
	if cod_charge:
		ensure_copy()
		account_head = frappe.get_cached_value("Commera Settings", "Commera Settings", "charge_account_head")
		add_cod_charge(preview, cod_charge, account_head)
	if payment_conditioned or cod_charge:
		summary["cash_on_delivery"] = get_charge_summary(preview)
	else:
		summary["cash_on_delivery"] = dict(summary)
	if get_discount_codes(preview):
		from commera.commera.doctype.commera_cart.commera_cart import get_code_states

		summary["cash_on_delivery"]["discount_codes"] = get_code_states(preview)
	return summary


def get_payable_total(quotation, payment_mode: str) -> float:
	if is_cod(payment_mode):
		return get_checkout_summary(quotation)["cash_on_delivery"]["amount_due"]
	return get_amount_due(quotation)
