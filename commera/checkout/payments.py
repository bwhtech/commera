from functools import partial
from math import ceil

import frappe
from bwh_payments_core.connectors import GatewayUnavailableError
from bwh_payments_core.connectors.mpesa.gateway import (
	format_mpesa_phone,
	format_mpesa_phone_for_display,
	normalize_mpesa_phone,
)
from bwh_payments_core.currency import to_minor_units
from frappe import _
from frappe.translate import print_language
from frappe.utils import validate_email_address
from frappe.utils.data import cint, cstr, flt, fmt_money

from commera import telemetry
from commera.abandoned_checkout.tracker import mark_checkout_recovered
from commera.analytics.events import log_purchase, set_attribution_fields
from commera.cart_charges import (
	copy_delivery_option_to_order,
	get_charge_amount,
	is_delivery_unavailable,
	reprice_shipping_discount,
)
from commera.cart_prices import (
	describe_items,
	get_document_market,
	get_market_handle,
	is_priced_in,
	validate_available,
)
from commera.cart_stock import validate_stock_available
from commera.checkout.addresses import (
	is_party_address,
	set_cod_charges,
	update_delivery_charges,
	validate_checkout_addresses,
	validate_persisted_address_countries,
)
from commera.checkout_hooks import filter_payment_methods, get_cart_refusal
from commera.checkout_state import (
	COD_TOTAL_TTL_SECONDS,
	CheckoutPriceChangedError,
	checkout_payment_start_lock,
	copy_purchase_order,
	fix_payment_schedule_dates,
	get_checkout_version,
	get_cod_total_key,
	get_confirmation_url,
	get_open_gateway_payment_request,
	get_order_shopper,
	get_payable_total,
	get_payment_in_progress_message,
	recheck_cart_checkout,
	refuse_payment,
	release_cart_payment_requests,
	save_cart_quotation,
	save_cod_review,
	set_delivery_date,
	stamp_order_owner,
	validate_cod_total,
	validate_reviewed_checkout,
)
from commera.commera_ecommerce.doctype.commera_cart.commera_cart import (
	clear_ordered_cart,
	get_session_cart,
)
from commera.commera_payment_gateways.connectors import (
	PROFILE_DOCTYPE,
	get_available_payment_modes,
	get_payment_modes_for_currency,
	is_phone_collected,
	resolve_payment_mode,
)
from commera.commera_payment_gateways.shopper_payment import get_checkout_payment
from commera.compat import _make_sales_order, make_sales_invoice
from commera.core import (
	COD_PAYMENT_MODE,
	get_user_email,
	is_cod,
	system_user_session,
)
from commera.discounts.selection import get_discount_codes, get_unusable_code_reason
from commera.discounts.usage import check_discount_capacity
from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
from commera.gift_cards.checkout import has_gift_card_items
from commera.gift_cards.holds import (
	bind_holds_to_payment_request,
	create_holds_for_quotation,
	get_hold_ttl_minutes,
	redeem_locked_gift_cards_for_order,
	release_holds_by_names,
	verify_locked_gift_cards_for_full_checkout,
)
from commera.gift_cards.redemption import (
	copy_gift_card_allocations_to_order,
	get_amount_due,
	get_gift_card_allocations,
	get_gift_card_amount,
	refresh_quotation_gift_cards,
)
from commera.guest import is_guest, is_guest_cart
from commera.invoice_currency import get_invoice_currency_error
from commera.item_price_guard import skip_auto_item_price
from commera.localization.market_prices import MarketPrices
from commera.order_access import get_order_link, set_order_access_key
from commera.orders.invoicing import create_payment_entry, create_sales_invoice, get_rounding_account
from commera.paid_checkout import keep_accepted_addresses, keep_accepted_checkout, note_checkout_changes
from commera.plugin_events import fire_event
from commera.sdk.format import isolate_left_to_right
from commera.taxes.business import validate_checkout_gstin


class MpesaPromptLimitError(frappe.ValidationError):
	pass


MPESA_STK_RATE_LIMIT = 5
MPESA_STK_RATE_WINDOW_SECONDS = 10 * 60
MPESA_QUERY_INTERVAL_SECONDS = 10


def open_checkout(
	quotation,
	payment_mode: str,
	delivery_option: str | None = None,
	expected_total: float | None = None,
	is_reviewed: bool = False,
	payment_phone: str | None = None,
	*,
	pending_requests=None,
):
	"""`is_reviewed`: the buyer approved this checkout in a review, so cash on delivery must place it as is.
	`payment_phone` is the number a gateway that collects a phone charges; the Address keeps its own."""
	if pending_requests is None:
		with checkout_payment_start_lock(quotation) as requests:
			return open_checkout(
				quotation,
				payment_mode,
				delivery_option,
				expected_total,
				is_reviewed,
				payment_phone,
				pending_requests=requests,
			)
	validate_persisted_address_countries(quotation)
	validate_delivery_option(quotation, delivery_option)
	validate_cart(quotation)
	quotation.flags.strict_plugin_fees = True
	drop_refused_codes(quotation, persist=not pending_requests)
	update_delivery_charges(quotation, persist=not pending_requests)
	drop_refused_gift_cards(quotation, persist=not pending_requests)
	validate_cart_hooks(quotation)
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
		place_order(
			quotation,
			payment_mode=GIFT_CARD_PAYMENT_MODE,
			gift_card_allocations=get_gift_card_allocations(quotation),
		)
		return {"order_url": get_confirmation_url(quotation.name)}
	payment_methods = get_checkout_payment_methods(quotation, strict=True)

	if is_cod(payment_mode):
		if COD_PAYMENT_MODE not in payment_methods:
			if get_gift_card_amount(quotation) > 0:
				message = _("Cash on delivery is not available when paying with a gift card.")
			elif has_gift_card_items(quotation):
				message = _("Cash on delivery is not available for orders containing gift cards.")
			else:
				message = _("Cash on delivery is not available.")
			refuse_payment(message, quotation.name)
		validate_checkout_addresses(quotation)
		save_replacement_checkout(quotation, pending_requests, payment_mode)
		payable_total = get_payable_total(quotation, payment_mode)
		frappe.cache.set_value(
			get_cod_total_key(quotation.name), payable_total, expires_in_sec=COD_TOTAL_TTL_SECONDS
		)
		save_cod_review(quotation.name, payable_total if is_reviewed else None, quotation=quotation)
		return {"order_url": get_confirmation_url(quotation.name, payment_mode=COD_PAYMENT_MODE)}

	gateway = resolve_payment_mode(payment_mode)
	if not gateway:
		refuse_payment(
			_("Please select a valid payment mode."),
			quotation.name,
			requested=payment_mode,
			available=get_available_payment_modes(),
		)
	if gateway not in payment_methods:
		refuse_payment(
			_("This payment method is not available for your order."),
			quotation.name,
			gateway=gateway,
			currency=quotation.currency,
		)
	validate_invoice_currency(quotation)
	validate_checkout_addresses(quotation)
	# Only placement may lock discount counters. A gateway call can take several seconds.
	check_discount_capacity(quotation, for_update=False)
	charge_amount = amount_due
	customer = get_gateway_customer(quotation)
	validate_mpesa_checkout(quotation, gateway, charge_amount, customer, payment_phone)

	save_replacement_checkout(quotation, pending_requests, payment_mode)
	hold_names: list[str] = []
	if gift_card_amount > 0:
		hold_names = create_holds_for_quotation(
			quotation,
			get_gift_card_allocations(quotation),
			ttl_minutes=get_hold_ttl_minutes(gateway),
		)
		# Drop DB locks before outbound gateway HTTP; active holds protect balances across concurrent tabs.
		frappe.db.commit()  # nosemgrep: frappe-manual-commit

	try:
		payment_request = frappe.get_doc(
			{
				"doctype": "Gateway Payment Request",
				"gateway": gateway,
				"amount": charge_amount,
				"currency_code": quotation.currency,
				"company": quotation.company,
				"ref_doctype": quotation.doctype,
				"ref_docname": quotation.name,
				"customer_ref": quotation.party_name,
				"customer_address": quotation.customer_address,
				**customer,
			}
		).insert(ignore_permissions=True)
	except Exception:
		if hold_names:
			release_holds_by_names(hold_names)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit  # keep hold release past exception rollback
		raise

	if hold_names:
		bind_holds_to_payment_request(hold_names, payment_request.name)

	if is_reviewed and is_phone_collected(gateway):
		frappe.cache.set_value(
			f"commera:prompt_review:{payment_request.name}",
			get_checkout_version(quotation),
			expires_in_sec=24 * 60 * 60,
		)
	return {"order_url": payment_request.order_url}


def validate_free_checkout(quotation, pending_requests):
	# A live charge could still settle. Don't query or cancel it to place a free order.
	if pending_requests:
		frappe.throw(get_payment_in_progress_message(pending_requests[0]), title=_("Checkout In Progress"))
	validate_checkout_addresses(quotation)
	validate_invoice_currency(quotation)


def save_replacement_checkout(quotation, pending_requests, payment_mode: str):
	if not pending_requests:
		return
	total = get_payable_total(quotation, payment_mode)
	release_cart_payment_requests(pending_requests, keep_synced_payment=True)
	save_cart_quotation(quotation)
	validate_expected_total(quotation, payment_mode, total)


def validate_mpesa_checkout(
	quotation, gateway: str, charge_amount: float, customer: dict, payment_phone: str | None = None
):
	if frappe.get_cached_value(PROFILE_DOCTYPE, gateway, "gateway_settings") != "Mpesa Gateway Settings":
		return
	if to_minor_units(charge_amount, quotation.currency) % 100 != 0:
		refuse_payment(
			_(
				"M-Pesa only supports whole-shilling totals. Enable rounded totals for this store or choose another payment method."
			),
			quotation.name,
			gateway=gateway,
			amount=charge_amount,
		)
	customer["customer_phone"] = format_mpesa_phone(
		cstr(payment_phone).strip() or customer.get("customer_phone")
	)
	enforce_mpesa_phone_rate_limit(customer["customer_phone"])


def enforce_mpesa_phone_rate_limit(phone: str | None):
	"""Counted before the push, so parallel carts cannot send more prompts to one number."""
	msisdn = normalize_mpesa_phone(phone)
	if not msisdn:
		return
	key = frappe.cache.make_key(f"commera:mpesa_stk_limit:{msisdn}")
	count = frappe.cache.incrby(key, 1)
	if count == 1:
		frappe.cache.expire(key, MPESA_STK_RATE_WINDOW_SECONDS)
	if count > MPESA_STK_RATE_LIMIT:
		minutes = ceil(max(frappe.cache.ttl(key), 1) / 60)
		frappe.throw(
			_("You can send a new prompt to {0} in {1} minutes.").format(
				isolate_left_to_right(format_mpesa_phone_for_display(msisdn)), minutes
			),
			title=_("Too Many Requests"),
			exc=MpesaPromptLimitError,
		)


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
				"Card payments in {0} are not available for this store yet. Choose another payment method or contact the store."
			).format(quotation.currency),
			quotation.name,
			currency=quotation.currency,
			reason=reason,
		)


def get_checkout_payment_methods(quotation, strict: bool = False) -> list[str]:
	"""Gateways that can charge the cart's currency, and cash on delivery, which has no currency limit."""
	currency = quotation.currency if quotation else MarketPrices.current().currency
	payment_methods = get_payment_modes_for_currency(currency)
	if frappe.get_cached_value("Commera Settings", "Commera Settings", "cod_enabled") and not (
		quotation and (has_gift_card_items(quotation) or get_gift_card_amount(quotation) > 0)
	):
		payment_methods.append(COD_PAYMENT_MODE)
	if not quotation:
		return payment_methods
	if is_delivery_unavailable(quotation):
		return []
	return filter_payment_methods(quotation, payment_methods, strict)


def get_gateway_customer(quotation) -> dict:
	if quotation.custom_guest_cart_key:
		# The cart's contact may be an account the guest does not own, so only what they typed is sent.
		return {
			"customer_email": get_gateway_email(quotation.contact_email),
			"customer_phone": frappe.db.get_value("Address", quotation.customer_address, "phone"),
		}

	customer_contact = (
		frappe.db.get_value(
			"Contact",
			quotation.contact_person,
			["email_id", "first_name", "last_name"],
			as_dict=True,
		)
		or frappe._dict()
	)
	contact_phone = frappe.db.get_value(
		"Contact Phone",
		{"parent": quotation.contact_person, "parenttype": "Contact", "idx": 1},
		"phone",
	)
	address_phone = (
		frappe.db.get_value("Address", quotation.customer_address, "phone")
		if is_party_address(quotation.party_name, quotation.customer_address)
		else None
	)
	return {
		"customer_email": get_gateway_email(customer_contact.email_id),
		"customer_forenames": customer_contact.first_name,
		"customer_surname": customer_contact.last_name,
		"customer_phone": address_phone or contact_phone or quotation.contact_mobile,
	}


def validate_cart(quotation):
	for row in quotation.items:
		qty = flt(row.qty)
		if qty != cint(qty) or qty < 1:
			frappe.throw(_("Each cart line needs a whole quantity of at least 1. Please review your cart."))
	validate_stock_available(
		[
			{
				"variant": {"item_code": row.item_code},
				"item": {"display_name": row.get("item_name")},
				"qty": row.qty,
			}
			for row in quotation.items
		],
		from_quotation=True,
	)
	validate_cart_market(quotation)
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
	if server_cart := get_session_cart():
		for entry in dropped:
			server_cart.remove_gift_card(entry["gift_card"])
		server_cart.save(ignore_permissions=True)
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


def get_gateway_email(contact_email: str | None) -> str | None:
	if valid_email := validate_email_address(contact_email or "", throw=False):
		return valid_email

	if frappe.session.user == "Guest":
		return None

	user_email = frappe.db.get_value("User", frappe.session.user, "email")
	return validate_email_address(user_email or "", throw=False) or None


def place_order(
	quotation,
	payment_mode: str,
	gateway_amount=None,
	gateway_reference=None,
	*,
	gateway_request=None,
	gift_card_allocations=None,
	active_holds_by_card=None,
):
	"""The webhook uses the system language. Keep the cart language for amounts in words and email links."""
	with print_language(quotation.language):
		return place_paid_order(
			quotation,
			payment_mode,
			gateway_amount,
			gateway_reference,
			gateway_request=gateway_request,
			gift_card_allocations=gift_card_allocations,
			active_holds_by_card=active_holds_by_card,
		)


def place_paid_order(
	quotation,
	payment_mode: str,
	gateway_amount=None,
	gateway_reference=None,
	*,
	gateway_request=None,
	gift_card_allocations=None,
	active_holds_by_card=None,
):
	# No address check: checkout start checked it, and the payment is captured now. A change since gets a note.
	shopper = get_order_shopper(quotation)
	with system_user_session(), skip_auto_item_price():
		if gift_card_allocations and not gateway_request:
			gift_card_allocations = verify_locked_gift_cards_for_full_checkout(quotation)
		if gift_card_allocations:
			quotation.flags.commera_freeze_gift_card_allocations = True
		changes = keep_accepted_checkout(quotation)
		fix_payment_schedule_dates(quotation)
		quotation.flags.ignore_permissions = True
		quotation.submit()

		sales_order = _make_sales_order(quotation.name, ignore_permissions=True)
		keep_accepted_addresses(sales_order, quotation)
		copy_purchase_order(sales_order, quotation)
		copy_gift_card_allocations_to_order(sales_order, quotation)
		sales_order.custom_ecommerce_payment_mode = payment_mode
		copy_delivery_option_to_order(quotation.name, sales_order)
		set_delivery_date(sales_order)
		fix_payment_schedule_dates(sales_order)
		set_attribution_fields(sales_order)
		sales_order.flags.ignore_permissions = True
		sales_order.flags.commera_paid_capture = gateway_request is not None
		sales_order.insert()
		set_order_access_key(sales_order)
		sales_order.submit()
		note_withdrawn_lines(sales_order, quotation)
		note_checkout_changes(sales_order, changes)

		paid = invoice_settled_order(
			sales_order,
			payment_mode,
			gateway_amount,
			gateway_reference,
			gateway_request,
			gift_card_allocations=gift_card_allocations,
			active_holds_by_card=active_holds_by_card,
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
	gift_card_allocations=None,
	active_holds_by_card=None,
):
	"""A free order must stay free through both ERPNext mappings."""
	if gift_card_allocations:
		sales_invoice = make_sales_invoice(sales_order.name, ignore_permissions=True)
		keep_accepted_addresses(sales_invoice, sales_order)
		sales_invoice.flags.ignore_permissions = True
		sales_invoice.insert()
		sales_invoice.submit()
		redeem_locked_gift_cards_for_order(
			sales_order,
			sales_invoice,
			gift_card_allocations,
			active_holds_by_card=active_holds_by_card,
		)
		if flt(gateway_amount) > 0:
			sales_invoice.reload()
			capture = create_payment_entry(
				sales_invoice, payment_mode, flt(gateway_amount), gateway_reference
			)
			if gateway_request and capture:
				gateway_request.db_set("capture_payment_entry", capture.name, update_modified=False)
		return True

	if not payment_mode:
		validate_expected_total(sales_order, payment_mode, 0)
	if flt(gateway_amount) <= 0 and get_charge_amount(sales_order) != 0:
		return False
	invoice = create_sales_invoice(
		sales_order, payment_mode, flt(gateway_amount), gateway_reference, gateway_request=gateway_request
	)
	if not payment_mode:
		validate_expected_total(invoice, payment_mode, 0)
	return True


def record_checkout_purchase(sales_order, shopper, payment_mode, paid):
	log_purchase(sales_order, visitor_user=shopper)
	fire_event("order_placed", "Sales Order", sales_order.name)
	if paid:
		fire_event("order_paid", "Sales Order", sales_order.name)
		if has_gift_card_items(sales_order):
			from commera.gift_cards.fulfillment import fulfill_order_gift_cards

			fulfill_order_gift_cards(sales_order.name)
	provider = "free"
	if payment_mode == GIFT_CARD_PAYMENT_MODE:
		provider = "gift_card"
	elif payment_mode:
		gateway_settings = frappe.get_cached_value(PROFILE_DOCTYPE, payment_mode, "gateway_settings")
		provider = telemetry.get_provider(gateway_settings)
	telemetry.capture("order_received", {"payment_mode": provider})


def resolve_checkout_payment(reference_id: str, payment_mode: str | None = None):
	payment_request = get_gateway_payment_request(reference_id)
	if payment_request:
		validate_reference_owner(payment_request.ref_doctype, payment_request.ref_docname)
		if is_cod(payment_mode):
			# payment_mode is attacker-controlled: without this, &payment_mode=COD double-books a paid cart.
			refuse_payment(
				_("A card payment is already in progress for this order."),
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
		from commera.b2b.quotes import place_quote_cod_order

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
	from commera.b2b.settings import get_wholesale_customer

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


def place_cod_order(quotation_name: str):
	quotation = frappe.get_doc("Quotation", quotation_name, for_update=True)
	recheck_cart_checkout(quotation, set())
	validate_persisted_address_countries(quotation)
	# A COD confirmation can be posted without opening checkout, after a market switch.
	validate_cart(quotation)
	validate_checkout_addresses(quotation)
	validate_reviewed_checkout(quotation)
	shopper = get_order_shopper(quotation)
	quotation.flags.strict_plugin_fees = True
	drop_refused_codes(quotation)
	update_delivery_charges(quotation)
	validate_cart_hooks(quotation)
	if COD_PAYMENT_MODE not in get_checkout_payment_methods(quotation, strict=True):
		if get_gift_card_amount(quotation) > 0:
			message = _("Cash on delivery is not available when paying with a gift card.")
		elif has_gift_card_items(quotation):
			message = _("Cash on delivery is not available for orders containing gift cards.")
		else:
			message = _("Cash on delivery is not available.")
		refuse_payment(message, quotation.name)
	quotation.flags.commera_payment_kind = "cod"
	reprice_shipping_discount(quotation)
	with system_user_session(), skip_auto_item_price():
		fix_payment_schedule_dates(quotation)
		set_cod_charges(quotation)
		validate_cod_total(quotation)
		quotation.flags.ignore_permissions = True
		quotation.submit()
		# After commit: a deadlock retry rolls this placement back and checks the confirmed total again.
		frappe.db.after_commit.add(partial(frappe.cache.delete_value, get_cod_total_key(quotation.name)))

		sales_order = _make_sales_order(quotation_name, ignore_permissions=True)
		copy_purchase_order(sales_order, quotation)
		sales_order.custom_ecommerce_payment_mode = COD_PAYMENT_MODE
		set_delivery_date(sales_order)
		fix_payment_schedule_dates(sales_order)
		set_attribution_fields(sales_order)
		sales_order.flags.ignore_permissions = True
		sales_order.insert()
		set_order_access_key(sales_order)

	# COD orders count as purchases even while the Sales Order stays draft.
	stamp_order_owner(sales_order, shopper)
	clear_ordered_cart(quotation, shopper)
	mark_checkout_recovered(sales_order, quotation, shopper)
	log_purchase(sales_order, visitor_user=shopper)
	fire_event("order_placed", "Sales Order", sales_order.name)
	telemetry.capture("order_received", {"payment_mode": "cod"})
	return sales_order
