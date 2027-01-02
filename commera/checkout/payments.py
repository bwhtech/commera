import frappe
from bwh_payments_core.connectors import GatewayUnavailableError
from frappe import _
from frappe.utils.data import cint

from commera.b2b.quotes import place_quote_cod_order
from commera.b2b.settings import get_wholesale_customer
from commera.checkout.addresses import validate_checkout_addresses, validate_persisted_address_countries
from commera.checkout.approval import (
	approve_cod,
	get_checkout_version,
	validate_checkout_version,
	validate_expected_total,
)
from commera.checkout.charges import get_charge_amount
from commera.checkout.cod import COD_PAYMENT_MODE, is_cod
from commera.checkout.gateways import (
	choose_gateway,
	create_payment_request,
	get_checkout_payment_methods,
	get_gateway_customer,
	validate_mpesa_checkout,
)
from commera.checkout.guest import is_guest, is_guest_cart
from commera.checkout.placement import (
	get_confirmation_url,
	place_cod_order,
	place_order,
)
from commera.checkout.refusals import CheckoutPriceChangedError, refuse_payment
from commera.checkout.review import (
	drop_refused_gift_cards,
	keep_refreshed_gift_cards,
	reprice_for_payment,
	validate_cart,
	validate_delivery_option,
	validate_free_checkout,
	validate_invoice_currency,
)
from commera.checkout.session import (
	cart_needs_refresh,
	get_open_gateway_payment_request,
	lock_for_payment,
	release_cart_payment_requests,
	save_cart_quotation,
)
from commera.checkout.totals import get_payable_total
from commera.commera_payment_gateways.connectors import is_phone_collected
from commera.commera_payment_gateways.shopper_payment import get_checkout_payment
from commera.customers.party import get_user_email
from commera.discounts.usage import check_discount_capacity
from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
from commera.gift_cards.allocations import get_amount_due, get_gift_card_amount
from commera.gift_cards.redemption import (
	get_cod_refusal_reason,
	reserve_for_gateway,
)
from commera.orders.access import get_order_link
from commera.orders.invoicing import get_gateway_accounting_error
from commera.platform.session import system_user_session

MPESA_QUERY_INTERVAL_SECONDS = 10


def open_checkout(
	quotation,
	payment_mode: str,
	delivery_option: str | None = None,
	expected_total: float | None = None,
	payment_phone: str | None = None,
):
	"""Start paying for the checkout a shopper sees, with the delivery option and total it shows.
	`payment_phone` is the number a gateway that collects a phone charges; the Address keeps its own."""
	pending_requests = lock_for_payment(quotation)
	return start_payment(
		quotation, pending_requests, payment_mode, delivery_option, expected_total, payment_phone
	)


def open_reviewed_checkout(
	quotation,
	payment_mode: str,
	expected_total: float | None = None,
	expected_version: str | None = None,
	payment_phone: str | None = None,
):
	"""Start paying for the checkout of the server cart, which must still hold the cart's lines.
	With `expected_version`, any change since the buyer reviewed that version is refused."""
	pending_requests = lock_for_payment(quotation)
	if cart_needs_refresh(quotation):
		frappe.throw(
			_("Your cart has changed. Please choose your delivery again before placing your order."),
			title=_("Cart Changed"),
			exc=CheckoutPriceChangedError,
		)
	drop_refused_gift_cards(quotation, persist=not pending_requests)
	with keep_refreshed_gift_cards(quotation):
		validate_checkout_version(quotation, expected_version)
	return start_payment(
		quotation,
		pending_requests,
		payment_mode,
		quotation.custom_delivery_option,
		expected_total,
		payment_phone,
		is_reviewed=expected_version is not None,
	)


def start_payment(
	quotation,
	pending_requests: list,
	payment_mode: str,
	delivery_option: str | None,
	expected_total: float | None,
	payment_phone: str | None,
	*,
	is_reviewed: bool = False,
) -> dict:
	"""`is_reviewed`: the buyer approved this checkout in a review, so cash on delivery must place it as is."""
	validate_persisted_address_countries(quotation)
	validate_delivery_option(quotation, delivery_option)
	validate_cart(quotation)
	# Before the steps that save the cart: a save drops an unusable card without telling the shopper.
	drop_refused_gift_cards(quotation, persist=not pending_requests)
	reprice_for_payment(quotation, persist=not pending_requests)
	with keep_refreshed_gift_cards(quotation):
		validate_expected_total(quotation, payment_mode, expected_total)
	total_charge = get_charge_amount(quotation)
	gift_card_amount = get_gift_card_amount(quotation)
	amount_due = get_amount_due(quotation)
	if total_charge == 0 and get_payable_total(quotation, payment_mode) == 0:
		validate_free_checkout(quotation, pending_requests)
		place_order(quotation, payment_mode="")
		return {"order_url": get_confirmation_url(quotation.name)}
	if total_charge > 0 and gift_card_amount > 0 and amount_due == 0:
		validate_free_checkout(quotation, pending_requests)
		place_order(quotation, payment_mode=GIFT_CARD_PAYMENT_MODE)
		return {"order_url": get_confirmation_url(quotation.name)}
	payment_methods = get_checkout_payment_methods(quotation, strict=True)

	if is_cod(payment_mode):
		if COD_PAYMENT_MODE not in payment_methods:
			refuse_payment(
				get_cod_refusal_reason(quotation) or _("Cash on delivery is not available."),
				quotation.name,
			)
		validate_checkout_addresses(quotation)
		save_replacement_checkout(quotation, pending_requests, payment_mode)
		version = get_checkout_version(quotation) if is_reviewed else None
		approve_cod(quotation, get_payable_total(quotation, payment_mode), version)
		return {"order_url": get_confirmation_url(quotation.name, payment_mode=COD_PAYMENT_MODE)}

	gateway = choose_gateway(quotation, payment_mode, payment_methods)
	validate_invoice_currency(quotation)
	validate_gateway_accounting(quotation, gateway)
	validate_checkout_addresses(quotation)
	# Only placement may lock discount counters. A gateway call can take several seconds.
	check_discount_capacity(quotation, for_update=False)
	charge_amount = amount_due
	customer = get_gateway_customer(quotation)
	validate_mpesa_checkout(quotation, gateway, charge_amount, customer, payment_phone)

	save_replacement_checkout(quotation, pending_requests, payment_mode)
	try:
		payment_request = reserve_for_gateway(
			quotation,
			gateway,
			lambda: create_payment_request(quotation, gateway, charge_amount, customer),
		)
	except (frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError):
		raise
	except GatewayUnavailableError as error:
		refuse_payment(
			_("{0} is temporarily unavailable. Please try again in a moment or choose another payment method.").format(
				gateway
			),
			quotation.name,
			gateway=gateway,
			reason=str(error) or type(error).__name__,
		)
	except Exception as error:
		frappe.log_error(
			title=f"Payment request failed for {gateway}"[:140],
			reference_doctype="Quotation",
			reference_name=quotation.name,
		)
		frappe.throw(
			_("{0} is temporarily unavailable. Please try again in a moment or choose another payment method.").format(
				gateway
			)
		) from error

	if is_reviewed and is_phone_collected(gateway):
		frappe.cache.set_value(
			f"commera:prompt_review:{payment_request.name}",
			get_checkout_version(quotation),
			expires_in_sec=24 * 60 * 60,
		)
	return {"order_url": payment_request.order_url}


def validate_gateway_accounting(quotation, gateway: str):
	if reason := get_gateway_accounting_error(quotation.company, gateway):
		refuse_payment(
			_(
				"Payments with {0} are temporarily unavailable. Please choose another payment method or contact the store."
			).format(gateway),
			quotation.name,
			gateway=gateway,
			reason=reason,
		)


def save_replacement_checkout(quotation, pending_requests, payment_mode: str):
	if not pending_requests:
		return
	total = get_payable_total(quotation, payment_mode)
	release_cart_payment_requests(pending_requests, keep_synced_payment=True)
	save_cart_quotation(quotation)
	validate_expected_total(quotation, payment_mode, total)


def resolve_checkout_payment(reference_id: str, payment_mode: str | None = None):
	payment_request = get_gateway_payment_request(reference_id)
	if payment_request:
		validate_reference_owner(payment_request.ref_doctype, payment_request.ref_docname)
		if is_cod(payment_mode):
			# payment_mode is attacker-controlled: without this, &payment_mode=COD double-books a paid cart.
			refuse_payment(
				_("A payment is already in progress for this order."),
				payment_request.ref_docname,
				payment_request=payment_request.name,
			)
		if payment_request.status == "Pending":
			sync_pending_request(payment_request)
		return {
			"status": payment_request.status,
			"gateway": payment_request.gateway,
			"payment": get_checkout_payment(payment_request),
			**purchase_summary(payment_request),
		}

	validate_reference_owner("Quotation", reference_id)
	# Locked under for_update: a second confirm (double click, retry) waits and returns the placed order.
	row = frappe.db.get_value(
		"Quotation",
		reference_id,
		["docstatus", "commera_is_b2b_quote", "commera_b2b_sales_order"],
		as_dict=True,
		for_update=True,
	)
	if row and cint(row.commera_is_b2b_quote):
		if row.commera_b2b_sales_order:
			return {
				"status": "Paid",
				**sales_order_purchase_summary(frappe.get_doc("Sales Order", row.commera_b2b_sales_order)),
			}
		if not is_cod(payment_mode):
			refuse_payment(_("No payment record found for this order."), reference_id)
		if not frappe.get_cached_value("Commera Settings", "Commera Settings", "cod_enabled"):
			refuse_payment(_("Cash on delivery is not available."), reference_id)
		sales_order = place_quote_cod_order(reference_id)
		return {"status": "Paid", **sales_order_purchase_summary(sales_order)}
	if row and cint(row.docstatus) == 1:
		return {"status": "Paid", **quotation_purchase_summary(reference_id)}

	if not is_cod(payment_mode):
		refuse_payment(_("No payment record found for this order."), reference_id)
	if not frappe.db.get_single_value("Commera Settings", "cod_enabled"):
		refuse_payment(_("Cash on delivery is not available."), reference_id)

	sales_order = place_cod_order(reference_id)
	return {"status": "Paid", **sales_order_purchase_summary(sales_order)}


def sync_pending_request(payment_request):
	"""A brief gateway outage keeps the page pending. A phone gateway is asked at most every 10 seconds;
	its callback still settles the request at any time."""
	if is_phone_collected(payment_request.gateway):
		query_key = f"commera:mpesa_query:{payment_request.name}"
		if frappe.cache.get_value(query_key):
			return
		frappe.cache.set_value(query_key, 1, expires_in_sec=MPESA_QUERY_INTERVAL_SECONDS)
	try:
		with system_user_session():
			payment_request.sync_status()
	except GatewayUnavailableError:
		frappe.clear_last_message()


def get_gateway_payment_request(reference_id: str):
	"""Look a request up by gateway session id, then by our own name, then by the Quotation it opened against.

	The Quotation fallback is what stops the COD branch running on a cart with a live gateway session.
	"""
	name = frappe.db.get_value("Gateway Payment Request", {"order_ref": reference_id}, "name")
	name = name or frappe.db.get_value("Gateway Payment Request", reference_id, "name")
	name = name or get_open_gateway_payment_request(reference_id)
	return frappe.get_doc("Gateway Payment Request", name) if name else None


def validate_reference_owner(doctype: str, docname: str):
	if is_guest():
		if not is_guest_cart(get_reference_quotation(doctype, docname)):
			raise frappe.PermissionError
		return

	# Scoped to the cart's own contact, or an approved wholesale buyer on the same customer account.
	if frappe.db.exists(doctype, {"name": docname, "contact_email": get_user_email()}):
		return
	customer = get_wholesale_customer()
	if customer and customer.get("commera_b2b_status") == "Approved":
		if doctype == "Quotation" and frappe.db.exists(
			"Quotation",
			{
				"name": docname,
				"quotation_to": "Customer",
				"party_name": customer.name,
				"commera_is_b2b_quote": 1,
			},
		):
			return
		if doctype == "Sales Order" and frappe.db.exists(
			"Sales Order",
			{"name": docname, "customer": customer.name, "commera_is_wholesale": 1},
		):
			return
	raise frappe.PermissionError


def get_reference_quotation(doctype: str, docname: str) -> str | None:
	if doctype == "Quotation":
		return docname
	return frappe.db.get_value("Sales Order Item", {"parent": docname}, "prevdoc_docname")


def purchase_summary(payment_request):
	if payment_request.ref_doctype == "Sales Order":
		return sales_order_purchase_summary(
			frappe.get_doc("Sales Order", payment_request.ref_docname, for_update=True)
		)
	return quotation_purchase_summary(payment_request.ref_docname)


def sales_order_purchase_summary(sales_order):
	# order_name must match events.log_purchase's order_id, or Meta will not dedupe the two Purchase hits.
	if not sales_order:
		return {}
	return {
		"order_name": sales_order.name,
		"order_link": get_order_link(sales_order, from_request=True),
		"grand_total": sales_order.grand_total,
		"currency": sales_order.currency,
	}


def quotation_purchase_summary(quotation_name: str):
	# COD orders stay draft, so a repeat confirm must find docstatus 0 too.
	sales_order = frappe.db.get_value(
		"Sales Order Item",
		{"prevdoc_docname": quotation_name, "docstatus": ("<", 2)},
		"parent",
		for_update=True,
	)
	if sales_order:
		return sales_order_purchase_summary(frappe.get_doc("Sales Order", sales_order, for_update=True))

	quotation = frappe.db.get_value("Quotation", quotation_name, ["grand_total", "currency"], as_dict=True)
	return {
		"order_name": quotation_name,
		"grand_total": quotation.grand_total if quotation else 0,
		"currency": quotation.currency if quotation else None,
	}
