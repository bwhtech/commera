"""Turns a paid, free, or cash on delivery cart into an order."""

from contextlib import nullcontext
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.translate import print_language
from frappe.utils import getdate, nowdate
from frappe.utils.data import cint, flt

from commera.abandoned_checkout.tracker import mark_checkout_recovered
from commera.analytics.events import log_purchase, set_attribution_fields
from commera.b2b.revocation import get_wholesale_settlement_refusal
from commera.checkout.addresses import validate_checkout_addresses, validate_persisted_address_countries
from commera.checkout.approval import (
	close_cod_approval,
	validate_cod_total,
	validate_expected_total,
	validate_reviewed_checkout,
)
from commera.checkout.charges import get_charge_amount
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.checkout.delivery import copy_delivery_option_to_order
from commera.checkout.gateways import get_checkout_payment_methods
from commera.checkout.guest import is_guest
from commera.checkout.item_price_guard import skip_auto_item_price
from commera.checkout.paid_checkout import (
	keep_accepted_addresses,
	keep_accepted_checkout,
	note_checkout_changes,
)
from commera.checkout.prices import describe_items, get_document_market, get_market_handle
from commera.checkout.quotation import fix_payment_schedule_dates
from commera.checkout.refusals import refuse_payment
from commera.checkout.review import (
	get_sold_item_codes,
	reprice_for_payment,
	set_cod_charges,
	validate_cart,
)
from commera.checkout.session import recheck_cart_checkout
from commera.checkout.stock import hold_order_stock
from commera.checkout.stock_holds import release_stock_holds
from commera.checkout.totals import reprice_shipping_discount
from commera.commera.doctype.commera_cart.commera_cart import clear_ordered_cart
from commera.commera_payment_gateways.connectors import PROFILE_DOCTYPE
from commera.customers.party import get_user_by_email
from commera.events.order_events import fire_order_paid
from commera.events.outbox import fire_event
from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
from commera.gift_cards.checkout import has_gift_card_items
from commera.gift_cards.fulfillment import fulfill_paid_order_gift_cards
from commera.gift_cards.redemption import TenderSettlement, get_cod_refusal_reason, lock_for_placement
from commera.localization import url
from commera.localization.market_prices import MarketPrices
from commera.orders.access import set_order_access_key
from commera.orders.invoicing import create_sales_invoice
from commera.platform import telemetry
from commera.platform.compat import _make_sales_order
from commera.platform.session import system_user_session


def get_confirmation_url(reference_id: str, payment_mode: str | None = None) -> str:
	query = {"reference_id": reference_id}
	if payment_mode:
		query["payment_mode"] = payment_mode
	return f"{url('/account/orders/confirmation')}?{urlencode(query)}"


def fill_order(sales_order, quotation, payment_mode: str):
	"""What every storefront order gets beside the fields ERPNext maps from the quotation."""
	copy_purchase_order(sales_order, quotation)
	sales_order.custom_ecommerce_payment_mode = payment_mode
	set_delivery_date(sales_order)
	fix_payment_schedule_dates(sales_order)
	set_attribution_fields(sales_order)


def copy_purchase_order(sales_order, quotation):
	if quotation.get("commera_is_wholesale") and quotation.get("commera_b2b_po_no"):
		sales_order.po_no = quotation.commera_b2b_po_no
		sales_order.po_date = getdate()


def set_delivery_date(sales_order):
	# ERPNext fills these only for order type "Sales"; drop-ship Purchase Orders copy them into Required By.
	sales_order.delivery_date = sales_order.delivery_date or sales_order.transaction_date or getdate()
	for item in sales_order.items:
		item.delivery_date = item.delivery_date or sales_order.delivery_date


def stamp_order_owner(sales_order, shopper: str) -> None:
	"""Hand the order back to the shopper who bought it: insert() runs as Administrator (see
	system_user_session), and every post-purchase screen gates on owner == frappe.session.user."""
	if not shopper or shopper == sales_order.owner:
		return
	sales_order.db_set("owner", shopper, update_modified=False)


def get_order_shopper(quotation) -> str | None:
	# Guest carts have no shopper account; resolve contact email so webhooks and staff syncs never own it.
	if quotation.custom_guest_cart_key:
		return None
	if shopper := get_user_by_email(quotation.contact_email):
		return shopper
	return None if is_guest() or frappe.session.user == "Administrator" else frappe.session.user


def note_withdrawn_lines(sales_order, quotation):
	"""A paid order is placed at its paid rates, whatever its market sells now. Staff learn what changed."""
	market = get_document_market(quotation)
	if not market:
		note = _("Placed at paid rates; market {0} no longer exists.").format(get_market_handle(quotation))
	elif unsold := MarketPrices.of(market).get_unavailable(get_sold_item_codes(quotation)):
		note = _("Placed at paid rates; {0} no longer prices {1}.").format(
			market.title, describe_items(unsold)
		)
	else:
		return
	sales_order.add_comment("Comment", note)


def place_order(
	quotation,
	payment_mode: str,
	gateway_amount=None,
	gateway_reference=None,
	*,
	gateway_request=None,
	tender_settlement: TenderSettlement | None = None,
):
	"""The webhook uses the system language. Keep the cart language for amounts in words and email links."""
	with print_language(quotation.language):
		return place_paid_order(
			quotation,
			payment_mode,
			gateway_amount,
			gateway_reference,
			gateway_request=gateway_request,
			tender_settlement=tender_settlement,
		)


def place_paid_order(
	quotation,
	payment_mode: str,
	gateway_amount=None,
	gateway_reference=None,
	*,
	gateway_request=None,
	tender_settlement: TenderSettlement | None = None,
):
	# No address check: checkout start checked it, and the payment is captured now. A change since gets a note.
	shopper = get_order_shopper(quotation)
	with system_user_session(), skip_auto_item_price():
		settlement_ctx = (
			nullcontext(tender_settlement) if tender_settlement is not None else lock_for_placement(quotation)
		)
		with settlement_ctx as settlement:
			changes = keep_accepted_checkout(quotation)
			fix_payment_schedule_dates(quotation)
			quotation.flags.ignore_permissions = True
			quotation.submit()

			sales_order = _make_sales_order(quotation.name, ignore_permissions=True)
			keep_accepted_addresses(sales_order, quotation)
			settlement.apply_to_order(sales_order, quotation)
			copy_delivery_option_to_order(quotation.name, sales_order)
			fill_order(sales_order, quotation, payment_mode)
			sales_order.flags.ignore_permissions = True
			sales_order.flags.commera_paid_capture = gateway_request is not None
			sales_order.insert()
			set_order_access_key(sales_order)
			sales_order.submit()
			release_stock_holds({"quotation": quotation.name})
			note_withdrawn_lines(sales_order, quotation)
			note_checkout_changes(sales_order, changes)

			paid = invoice_settled_order(
				sales_order,
				payment_mode,
				gateway_amount,
				gateway_reference,
				gateway_request,
				tender_settlement=settlement,
			)

	# Outside the switch: hand ownership to the shopper and log the purchase under their account.
	stamp_order_owner(sales_order, shopper)
	clear_ordered_cart(quotation, shopper)
	mark_checkout_recovered(sales_order, quotation, shopper)
	record_checkout_purchase(sales_order, shopper, payment_mode, paid)
	return sales_order


def invoice_settled_order(
	sales_order,
	payment_mode,
	gateway_amount,
	gateway_reference,
	gateway_request,
	*,
	tender_settlement: TenderSettlement | None = None,
):
	"""A free order must stay free through both ERPNext mappings."""
	has_tenders = bool(tender_settlement and tender_settlement.has_tenders)
	if not payment_mode and not has_tenders:
		validate_expected_total(sales_order, payment_mode, 0)
	if not has_tenders and flt(gateway_amount) <= 0 and get_charge_amount(sales_order) != 0:
		return False
	invoice = create_sales_invoice(
		sales_order,
		payment_mode,
		flt(gateway_amount),
		gateway_reference,
		gateway_request=gateway_request,
		tender_settlement=tender_settlement,
	)
	if not payment_mode and not has_tenders:
		validate_expected_total(invoice, payment_mode, 0)
	return True


def record_checkout_purchase(sales_order, shopper, payment_mode, paid):
	log_purchase(sales_order, visitor_user=shopper)
	fire_event("order_placed", "Sales Order", sales_order.name)
	if paid:
		fire_order_paid(sales_order.name)
		if has_gift_card_items(sales_order):
			fulfill_paid_order_gift_cards(sales_order.name)
	provider = "free"
	if payment_mode == GIFT_CARD_PAYMENT_MODE:
		provider = "gift_card"
	elif payment_mode:
		gateway_settings = frappe.get_cached_value(PROFILE_DOCTYPE, payment_mode, "gateway_settings")
		provider = telemetry.get_provider(gateway_settings)
	telemetry.capture("order_received", {"payment_mode": provider})


def place_cod_order(quotation_name: str):
	quotation = frappe.get_doc("Quotation", quotation_name, for_update=True)
	if quotation.order_type != "Shopping Cart" or cint(quotation.get("commera_is_b2b_quote")):
		raise frappe.PermissionError
	if not is_guest() and quotation.custom_guest_cart_key:
		raise frappe.PermissionError
	if quotation.status in ("Lost", "Expired", "Cancelled") or (
		quotation.valid_till and getdate(quotation.valid_till) < getdate(nowdate())
	):
		frappe.throw(_("This cart has expired. Please start a new checkout."))
	if cint(quotation.get("commera_is_wholesale")) and get_wholesale_settlement_refusal(quotation):
		raise frappe.PermissionError
	recheck_cart_checkout(quotation, set())
	validate_persisted_address_countries(quotation)
	# A COD confirmation can be posted without opening checkout, after a market switch.
	validate_cart(quotation)
	validate_checkout_addresses(quotation)
	validate_reviewed_checkout(quotation)
	shopper = get_order_shopper(quotation)
	reprice_for_payment(quotation)
	if COD_PAYMENT_MODE not in get_checkout_payment_methods(quotation, strict=True):
		refuse_payment(
			get_cod_refusal_reason(quotation) or _("Cash on delivery is not available."),
			quotation.name,
		)
	quotation.flags.commera_payment_kind = "cod"
	reprice_shipping_discount(quotation)
	with system_user_session(), skip_auto_item_price():
		fix_payment_schedule_dates(quotation)
		set_cod_charges(quotation)
		validate_cod_total(quotation)
		quotation.flags.ignore_permissions = True
		quotation.submit()
		close_cod_approval(quotation)

		sales_order = _make_sales_order(quotation_name, ignore_permissions=True)
		fill_order(sales_order, quotation, COD_PAYMENT_MODE)
		sales_order.flags.ignore_permissions = True
		sales_order.insert()
		hold_order_stock(sales_order)
		set_order_access_key(sales_order)

	# COD orders count as purchases even while the Sales Order stays draft.
	stamp_order_owner(sales_order, shopper)
	clear_ordered_cart(quotation, shopper)
	mark_checkout_recovered(sales_order, quotation, shopper)
	record_cod_purchase(sales_order, shopper)
	return sales_order


def record_cod_purchase(sales_order, shopper: str | None):
	log_purchase(sales_order, visitor_user=shopper)
	fire_event("order_placed", "Sales Order", sales_order.name)
	telemetry.capture("order_received", {"payment_mode": "cod"})
