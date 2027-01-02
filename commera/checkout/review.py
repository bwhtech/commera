"""The last look at a cart before payment or placement: what it refuses, and what it reprices."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils.data import cint, cstr, flt

from commera.checkout.addresses import validate_checkout_addresses, validate_store_pickup
from commera.checkout.charges import add_cod_charge, apply_plugin_fees, clear_pickup_charges, get_cod_charge
from commera.checkout.cod import get_charge_account_head
from commera.checkout.delivery import is_delivery_unavailable
from commera.checkout.invoice_currency import get_invoice_currency_error
from commera.checkout.item_price_guard import skip_auto_item_price
from commera.checkout.plugin_hooks import get_cart_refusal
from commera.checkout.prices import get_document_market, is_priced_in, validate_available
from commera.checkout.refusals import CheckoutPriceChangedError, refuse_payment
from commera.checkout.session import get_payment_in_progress_message, save_cart_quotation
from commera.checkout.stock import validate_stock_available
from commera.checkout.taxes import apply_market_taxes
from commera.checkout.totals import (
	clear_delivery_option,
	reprice_selected_option,
	reprice_shipping_discount,
	set_charges,
)
from commera.commera.doctype.commera_cart.commera_cart import (
	get_max_line_quantity,
	get_session_cart,
	parse_attributes,
)
from commera.discounts.pricing import refresh_code_discounts
from commera.discounts.selection import get_discount_codes, get_unusable_code_reason
from commera.gift_cards.allocations import get_doc_precision, get_gift_card_allocations
from commera.gift_cards.checkout import is_digital_only_doc
from commera.gift_cards.recipient import validate_gift_card_line_attributes
from commera.gift_cards.redemption import (
	allocate_gift_cards_on_quotation,
	get_cart_gift_card_ids,
	prune_cart_gift_cards,
)
from commera.localization.market_prices import MarketPrices
from commera.orders.invoicing import get_rounding_account
from commera.platform.session import system_user_session
from commera.taxes.business import validate_checkout_gstin


def set_cod_charges(quotation):
	if cod_charge := get_cod_charge(quotation):
		add_cod_charge(quotation, cod_charge, get_charge_account_head())
	# Saved even without a fee: submit keeps the cart's discounts, so this save prices them for cash on delivery.
	quotation.flags.ignore_permissions = True
	quotation.save()


def reprice_for_payment(quotation, *, persist: bool = True):
	"""Charge what the cart costs now, and refuse it when a code, an option, or a plugin no longer allows it.
	Without `persist` the cart is not saved, because another payment for it is still open."""
	quotation.flags.strict_plugin_fees = True
	drop_refused_codes(quotation, persist=persist)
	update_delivery_charges(quotation, persist=persist)
	validate_cart_hooks(quotation)


def update_delivery_charges(quotation, *, persist: bool = True):
	apply_market_taxes(quotation, get_document_market(quotation), switched=False)
	if is_digital_only_doc(quotation):
		clear_delivery_option(quotation, recalculate=False)
		set_charges(quotation)
	elif quotation.custom_is_store_pickup:
		# A cart saved as a pickup before the owner switched pickup off must not reach payment as one.
		validate_store_pickup(quotation.custom_store)
		clear_pickup_charges(quotation)
		apply_plugin_fees(quotation)
	elif not reprice_selected_option(quotation):
		set_charges(quotation)
		validate_delivery_available(quotation)
	if persist:
		save_cart_quotation(quotation)
	else:
		with system_user_session(), skip_auto_item_price():
			refresh_code_discounts(quotation)
			allocate_gift_cards_on_quotation(quotation)


def validate_delivery_available(quotation):
	if is_delivery_unavailable(quotation):
		# Not refuse_payment: the shopper can fix this, so it is no error to log.
		frappe.throw(
			_("We do not deliver to {0}. Please choose another address.").format(
				_(quotation.get_shipping_address().get("country"))
			),
			title=_("Delivery Not Available"),
		)


def validate_free_checkout(quotation, pending_requests):
	# A live charge could still settle. Don't query or cancel it to place a free order.
	if pending_requests:
		frappe.throw(get_payment_in_progress_message(pending_requests[0]), title=_("Checkout In Progress"))
	validate_checkout_addresses(quotation)
	validate_invoice_currency(quotation)


def validate_invoice_currency(quotation):
	"""A paid cart is invoiced in its own currency right after capture, so ERPNext must accept that first."""
	customer = quotation.party_name if quotation.quotation_to == "Customer" else None
	reason = get_invoice_currency_error(quotation.company, quotation.currency, customer)
	company = frappe.get_cached_doc("Company", quotation.company)
	if not reason and quotation.currency != company.default_currency and not get_rounding_account(company):
		reason = f"Company {company.name} has no Exchange Gain / Loss Account or Round Off Account"
	if reason:
		refuse_payment(
			_(
				"Payments in {0} are not available for this store right now. Choose another payment method or contact the store."
			).format(quotation.currency),
			quotation.name,
			currency=quotation.currency,
			reason=reason,
		)


def validate_cart(quotation):
	max_line_quantity = get_max_line_quantity()
	totals = {}
	for row in quotation.items:
		qty = flt(row.qty)
		if qty != cint(qty) or qty < 1:
			frappe.throw(_("Each cart line needs a whole quantity of at least 1. Please review your cart."))
		if not row.is_free_item:
			key = (row.item_code, tuple(sorted(parse_attributes(row.get("custom_line_attributes")).items())))
			totals[key] = totals.get(key, 0) + cint(qty)
			if totals[key] > max_line_quantity:
				frappe.throw(_("You can add at most {0} of an item.").format(max_line_quantity))
	validate_stock_available(
		[{"variant": {"item_code": row.item_code}, "qty": row.qty} for row in quotation.items],
		from_quotation=True,
		exclude_quotation=None if quotation.is_new() else quotation.name,
	)
	validate_cart_market(quotation)
	validate_gift_card_line_attributes(
		quotation.items, attribute_field="custom_line_attributes", require_future_window=True
	)
	if quotation.get("commera_is_wholesale") and not cstr(quotation.get("commera_b2b_po_no")).strip():
		if frappe.get_cached_doc("Commera Settings").get("b2b_require_po_number"):
			frappe.throw(_("Enter a purchase order number before placing your order."))
	validate_checkout_gstin(quotation)


def validate_cart_hooks(quotation):
	if refusal := get_cart_refusal(quotation):
		# Not refuse_payment: the shopper can fix this, so it is no error to log.
		frappe.throw(refusal)


def validate_cart_market(quotation):
	prices = MarketPrices.current()
	if not is_priced_in(quotation, prices):
		frappe.throw(
			_("Your cart was priced in another market. Please review it before placing your order."),
			title=_("Market Changed"),
			exc=CheckoutPriceChangedError,
		)
	validate_available(
		prices,
		get_sold_item_codes(quotation),
		_("{0} is not available in this market. Remove it from your cart to check out."),
	)


def get_sold_item_codes(quotation) -> list[str]:
	return [item.item_code for item in quotation.items if not item.is_free_item]


def drop_refused_codes(quotation, *, persist: bool = True):
	reasons = []
	codes = get_discount_codes(quotation)
	kept_codes = []
	for code in codes:
		if reason := get_unusable_code_reason(quotation, code):
			reasons.append(reason)
		else:
			kept_codes.append(code)
	if not reasons:
		return

	quotation.custom_discount_codes = "\n".join(kept_codes) or None
	reprice_shipping_discount(quotation)
	if not persist:
		frappe.throw(" ".join(reasons), exc=CheckoutPriceChangedError)
	save_cart_quotation(quotation)
	if server_cart := get_session_cart():
		for code in set(codes) - set(kept_codes):
			server_cart.remove_discount_code(code)
		server_cart.save(ignore_permissions=True)
	# nosemgrep: frappe-manual-commit  # kept past the throw below, or every retry would refuse again
	frappe.db.commit()
	frappe.throw(
		" ".join([*reasons, _("We removed the code and updated your total.")]),
		title=_("Discount Removed"),
		exc=CheckoutPriceChangedError,
	)


def drop_refused_gift_cards(quotation, *, persist: bool = True):
	dropped = refresh_quotation_gift_cards(quotation, persist=persist)
	if not dropped:
		return
	reasons = [entry["reason"] for entry in dropped if entry.get("reason")]
	if not persist:
		frappe.throw(" ".join(reasons), exc=CheckoutPriceChangedError)
	# nosemgrep: frappe-manual-commit  # kept past the throw below so retries see the updated total
	frappe.db.commit()
	frappe.throw(
		" ".join([*reasons, _("We removed the unavailable gift card and updated your total.")]),
		title=_("Gift Card Removed"),
		exc=CheckoutPriceChangedError,
	)


def validate_delivery_option(quotation, delivery_option: str | None):
	# Payment reprices the stored option, so it must be the one the shopper is looking at.
	if cstr(quotation.custom_delivery_option) == cstr(delivery_option):
		return

	frappe.throw(
		_("Your delivery option has changed. Please choose it again before placing your order."),
		title=_("Delivery Option Changed"),
		exc=CheckoutPriceChangedError,
	)


def refresh_quotation_gift_cards(quotation, *, persist: bool = True) -> list[dict]:
	"""Recompute allocations from live balances; returns any cards dropped as ineligible.
	A saved change sets `flags.gift_cards_refreshed` for `keep_refreshed_gift_cards`."""
	card_ids = get_cart_gift_card_ids(quotation)
	if not card_ids:
		return []
	precision = get_doc_precision(quotation)
	previous_allocations = get_gift_card_allocations(quotation)
	previous_amount = flt(quotation.get("commera_gift_card_amount"), precision)
	allocations, dropped = allocate_gift_cards_on_quotation(quotation, card_ids)
	changed = (
		bool(dropped)
		or allocations != previous_allocations
		or flt(quotation.get("commera_gift_card_amount"), precision) != previous_amount
	)
	if changed and persist and not quotation.is_new():
		save_cart_quotation(quotation)
		_prune_session_cart_gift_cards(dropped)
		quotation.flags.gift_cards_refreshed = True
	return dropped


@contextmanager
def keep_refreshed_gift_cards(quotation) -> Iterator[None]:
	"""Keep a saved gift card refresh past a refused checkout, or every retry would refuse again."""
	try:
		yield
	except CheckoutPriceChangedError:
		if quotation.flags.pop("gift_cards_refreshed", False):
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
		raise


def _prune_session_cart_gift_cards(dropped: Sequence[dict]) -> None:
	if not dropped:
		return
	server_cart = get_session_cart()
	if server_cart and prune_cart_gift_cards(server_cart, dropped):
		server_cart.save(ignore_permissions=True)
