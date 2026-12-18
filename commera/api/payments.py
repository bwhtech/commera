from contextlib import contextmanager
from functools import partial
from math import ceil
from urllib.parse import urlencode

import frappe
from bwh_payments_core.connectors import GatewayUnavailableError
from bwh_payments_core.connectors.mpesa.gateway import (
	format_mpesa_phone,
	format_mpesa_phone_for_display,
	normalize_mpesa_phone,
)
from bwh_payments_core.currency import to_minor_units
from erpnext.accounts.doctype.journal_entry.journal_entry import get_default_bank_cash_account
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.general_ledger import get_debit_credit_allowance
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.translate import print_language
from frappe.utils import getdate, validate_email_address
from frappe.utils.data import cint, cstr, flt, fmt_money, sha256_hash

from commera import telemetry
from commera.analytics.events import log_purchase, set_attribution_fields
from commera.api.cart import validate_stock_available
from commera.api.shipping import (
	add_cod_charge,
	clear_delivery_option,
	clear_pickup_charges,
	copy_delivery_option_to_order,
	get_charge_amount,
	get_checkout_summary,
	get_cod_charge,
	get_priced_checkout_summary,
	is_delivery_unavailable,
	reprice_selected_option,
	reprice_shipping_discount,
)
from commera.api.signup import get_placeholder_first_name, validate_single_email, validate_user_names
from commera.cart_prices import (
	apply_market,
	describe_items,
	get_document_market,
	get_market_handle,
	is_priced_in,
	price_regular_lines,
	validate_available,
)
from commera.cart_taxes import apply_market_taxes, clear_address_taxes
from commera.checkout_hooks import (
	apply_plugin_fees,
	filter_payment_methods,
	get_cart_refusal,
)
from commera.commera_ecommerce.doctype.commera_cart.commera_cart import (
	clear_ordered_cart,
	get_max_line_quantity,
	get_quantities_by_item_code,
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
	ADDRESS_TYPES,
	COD_PAYMENT_MODE,
	_get_cart_quotation,
	create_party,
	get_checkout_address_title,
	get_customer_contact,
	get_user_by_email,
	get_user_email,
	is_cod,
	new_cart_quotation,
	retry_on_deadlock,
	system_user_session,
)
from commera.discounts.pricing import refresh_code_discounts
from commera.discounts.selection import get_discount_codes, get_unusable_code_reason
from commera.guest import (
	get_guest_cart_name,
	is_guest,
	is_guest_cart,
	set_guest_cart_cookie,
	validate_guest_checkout_enabled,
)
from commera.invoice_currency import get_invoice_currency_error
from commera.item_price_guard import skip_auto_item_price
from commera.localization import url
from commera.localization.address_countries import AddressCountries
from commera.localization.address_states import normalize_phone, normalize_state
from commera.localization.market_prices import MarketPrices
from commera.order_access import get_order_link, set_order_access_key
from commera.paid_checkout import keep_accepted_addresses, keep_accepted_checkout, note_checkout_changes
from commera.plugin_events import fire_event, get_plugin_fieldnames
from commera.sdk import STORE_ORDER_TYPE
from commera.sdk.format import isolate_left_to_right
from commera.shipping.coverage import ships_to_address
from commera.taxes.business import NAME_FIELD as BILLING_NAME_FIELD
from commera.taxes.business import TAX_ID_FIELD as BILLING_TAX_ID_FIELD
from commera.taxes.business import set_billing_identity, validate_checkout_gstin
from commera.taxes.regional import india
from commera.utils import (
	get_charge_account_head,
	get_pickup_addresses,
	get_pickup_warehouses,
	get_untranslated_address_name,
	to_ascii_digits,
)


class CheckoutPriceChangedError(frappe.ValidationError):
	pass


class MpesaPromptLimitError(frappe.ValidationError):
	pass


COD_TOTAL_TTL_SECONDS = 24 * 60 * 60
MPESA_STK_RATE_LIMIT = 5
MPESA_STK_RATE_WINDOW_SECONDS = 10 * 60
MPESA_QUERY_INTERVAL_SECONDS = 10
ADDRESS_KINDS = ("billing_address", "shipping_address")


def get_open_gateway_payment_request(quotation_name: str) -> str | None:
	for status in ("Paid", "Pending"):
		open_request = frappe.db.get_value(
			"Gateway Payment Request",
			{"ref_doctype": "Quotation", "ref_docname": quotation_name, "status": status},
			"name",
		)
		if open_request:
			return open_request

	return None


def validate_cart_is_not_in_checkout(quotation_name: str) -> set[str]:
	if not quotation_name:
		return set()

	rows = frappe.get_all(
		"Gateway Payment Request",
		filters={
			"ref_doctype": "Quotation",
			"ref_docname": quotation_name,
			"status": ("in", ["Paid", "Pending"]),
		},
		fields=["name", "status"],
		order_by="name",
	)
	if any(row.status == "Paid" for row in rows):
		refuse_paid_cart()
	pending = [frappe.get_doc("Gateway Payment Request", row.name) for row in rows if row.status == "Pending"]
	return release_cart_payment_requests(pending)


def get_pending_cart_payment_requests(quotation_name: str, *, for_update: bool = False):
	names = frappe.get_all(
		"Gateway Payment Request",
		filters={"ref_doctype": "Quotation", "ref_docname": quotation_name, "status": "Pending"},
		pluck="name",
		order_by="name",
	)
	return [frappe.get_doc("Gateway Payment Request", name, for_update=for_update) for name in names]


def release_cart_payment_requests(requests, *, keep_synced_payment: bool = False) -> set[str]:
	released = set()
	for payment_request in requests:
		if payment_request.status == "Paid":
			refuse_paid_cart()
		if payment_request.status != "Pending":
			continue
		if payment_request.release_if_unpaid():
			released.add(payment_request.name)
			continue
		if payment_request.status == "Paid":
			if keep_synced_payment:
				# Keep the order placed by the paid hook when this checkout refuses to start.
				frappe.db.commit()  # nosemgrep: frappe-manual-commit
			refuse_paid_cart()
		frappe.throw(get_payment_in_progress_message(payment_request), title=_("Checkout In Progress"))

	return released


def recheck_cart_checkout(quotation, allowed_pending: set[str]):
	if quotation.is_new():
		return
	if quotation.docstatus != 0:
		refuse_paid_cart()

	requests = get_current_cart_payment_requests(quotation.name)
	if any(request.status == "Paid" for request in requests):
		refuse_paid_cart()
	for request in requests:
		# This can include uncommitted cancellations or rows already locked for payment start.
		if request.name not in allowed_pending:
			frappe.throw(get_payment_in_progress_message(request), title=_("Checkout In Progress"))


def get_current_cart_payment_requests(quotation_name: str):
	# Use a fresh snapshot without waiting on the request row: its paid hook may need our Quotation.
	connection = frappe.database.get_db(
		socket=frappe.conf.db_socket,
		host=frappe.conf.db_host,
		port=frappe.conf.db_port,
		user=frappe.conf.db_user or frappe.conf.db_name,
		password=frappe.conf.db_password,
		cur_db_name=frappe.conf.db_name,
	)
	try:
		return connection.get_values(
			"Gateway Payment Request",
			{
				"ref_doctype": "Quotation",
				"ref_docname": quotation_name,
				"status": ["in", ["Paid", "Pending"]],
			},
			["name", "status", "gateway", "customer_phone"],
			as_dict=True,
		)
	finally:
		connection.close()


def get_payment_in_progress_message(payment_request) -> str:
	if is_phone_collected(payment_request.gateway):
		return _("We sent an M-Pesa prompt to {0}. Wait for it to end, then try again.").format(
			isolate_left_to_right(format_mpesa_phone_for_display(payment_request.customer_phone))
		)
	return _(
		"A payment is already in progress for this order. Finish or cancel it before changing your cart."
	)


def refuse_paid_cart():
	frappe.throw(
		_("This order has already been paid. Open it from your account rather than changing the cart."),
		title=_("Already Paid"),
	)


def get_confirmation_url(reference_id: str, payment_mode: str | None = None) -> str:
	query = {"reference_id": reference_id}
	if payment_mode:
		query["payment_mode"] = payment_mode
	return f"{url('/account/orders/confirmation')}?{urlencode(query)}"


def refuse_payment(message: str, quotation: str | None = None, **context):
	details = {"quotation": quotation, "user": frappe.session.user, **context}
	frappe.log_error(
		title=f"Checkout refused: {message}"[:140],
		message="\n".join(f"{key}: {value}" for key, value in details.items()),
		reference_doctype="Quotation" if quotation else None,
		reference_name=quotation,
		defer_insert=True,
	)
	frappe.throw(message)


# Guest checkout: refuses any caller without a guest cart cookie, and is rate limited.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
def initiate_checkout_with_mode(
	payment_mode: str,
	delivery_option: str | None = None,
	expected_total: float | None = None,
	payment_phone: str | None = None,
):
	quotation = _get_cart_quotation()
	with checkout_payment_start_lock(quotation) as pending_requests:
		return open_checkout(
			quotation,
			payment_mode,
			delivery_option,
			expected_total,
			payment_phone=payment_phone,
			pending_requests=pending_requests,
		)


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
	validate_persisted_address_countries(quotation)
	validate_delivery_option(quotation, delivery_option)
	if pending_requests is None:
		validate_cart_is_not_in_checkout(quotation.name)
	validate_cart(quotation)
	quotation.flags.strict_plugin_fees = True
	drop_refused_codes(quotation, persist=not pending_requests)
	update_delivery_charges(quotation, persist=not pending_requests)
	validate_cart_hooks(quotation)
	validate_expected_total(quotation, payment_mode, expected_total)
	payment_methods = get_checkout_payment_methods(quotation, strict=True)

	if is_free_order(quotation, payment_mode):
		return place_free_order(quotation, payment_methods, pending_requests, payment_mode)

	if is_cod(payment_mode):
		if COD_PAYMENT_MODE not in payment_methods:
			refuse_payment(_("Cash on delivery is not available."), quotation.name)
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
	charge_amount = get_charge_amount(quotation)
	customer = get_gateway_customer(quotation)
	validate_mpesa_checkout(quotation, gateway, charge_amount, customer, payment_phone)

	save_replacement_checkout(quotation, pending_requests, payment_mode)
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

	return {"order_url": payment_request.order_url}


def is_free_order(quotation, payment_mode: str) -> bool:
	return get_charge_amount(quotation) <= 0 and get_payable_total(quotation, payment_mode) <= 0


def place_free_order(quotation, payment_methods: list[str], pending_requests, payment_mode: str) -> dict:
	if not payment_methods:
		refuse_payment(_("This payment method is not available for your order."), quotation.name)
	validate_invoice_currency(quotation)
	save_replacement_checkout(quotation, pending_requests, payment_mode)
	place_order(quotation, payment_mode="")
	return {"order_url": get_confirmation_url(quotation.name)}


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
	if frappe.get_cached_value("Commera Settings", "Commera Settings", "cod_enabled"):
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


def get_cod_total_key(quotation_name: str) -> str:
	return f"commera:cod_total:{quotation_name}"


REVIEWED_CHECKOUT_FIELD = "custom_reviewed_checkout"
REVIEWED_TOTAL_FIELD = "custom_reviewed_total"
VERSIONED_ADDRESS_FIELDS = ("address_line1", "address_line2", "city", "state", "pincode", "country", "phone")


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
		"lines": [(row.item_code, flt(row.qty), flt(row.rate)) for row in quotation.items],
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
	return sha256_hash(frappe.as_json(content))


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


def get_payable_total(quotation, payment_mode: str) -> float:
	if is_cod(payment_mode):
		return get_checkout_summary(quotation)["cash_on_delivery"]["total"]
	return get_charge_amount(quotation)


def get_gateway_email(contact_email: str | None) -> str | None:
	if valid_email := validate_email_address(contact_email or "", throw=False):
		return valid_email

	if frappe.session.user == "Guest":
		return None

	user_email = frappe.db.get_value("User", frappe.session.user, "email")
	return validate_email_address(user_email or "", throw=False) or None


def gateway_mode_of_payment(gateway: str) -> str:
	mode_of_payment = frappe.db.get_value("Mode of Payment", (gateway or "").strip(), "name")
	if not mode_of_payment:
		frappe.throw(_("No Mode of Payment found matching gateway {0}").format(frappe.bold(gateway)))
	return mode_of_payment


@contextmanager
def cart_write_lock(quotation):
	if quotation.is_new():
		yield quotation
		return

	quotation.flags.for_update = True
	quotation.reload()
	yield quotation


@contextmanager
def checkout_payment_start_lock(quotation):
	"""Keep pending sessions locked until the new payment is validated."""
	requests = (
		[] if quotation.is_new() else get_pending_cart_payment_requests(quotation.name, for_update=True)
	)
	with cart_write_lock(quotation):
		recheck_cart_checkout(quotation, {request.name for request in requests})
		yield requests


@contextmanager
def checkout_write_lock_by_name(quotation_name: str):
	"""Lock order matching checkout_write_lock without loading the Quotation twice."""
	released = validate_cart_is_not_in_checkout(quotation_name)
	quotation = frappe.get_doc("Quotation", quotation_name, for_update=True)
	recheck_cart_checkout(quotation, released)
	yield quotation


@contextmanager
def checkout_write_lock(quotation):
	"""Lock order for every cart edit: pending payment requests, then Quotation, then Commera Cart.
	The paid hook holds its request while it waits for the Quotation, so payments resolve first."""
	released = set() if quotation.is_new() else validate_cart_is_not_in_checkout(quotation.name)
	with cart_write_lock(quotation):
		recheck_cart_checkout(quotation, released)
		yield quotation


def validate_store_gst_address(quotation):
	if quotation.get("company_gstin") or not india.is_gst_address_missing(quotation.company):
		return
	refuse_payment(
		_("This store can't take orders right now. Please contact the store."),
		None if quotation.is_new() else quotation.name,
		reason=f"{quotation.company} is registered for GST but has no business address with its GSTIN. "
		"Add it in Settings > Taxes.",
	)


def save_cart_quotation(quotation):
	"""Persist the shopper's own cart, elevated. Saving resolves the receivable account, and ERPNext's
	account_perm_check calls frappe.has_permission("Account") directly - no ignore_permissions reaches it."""
	validate_store_gst_address(quotation)
	if quotation.is_new():
		telemetry.capture("checkout_started")
	if india.is_installed():
		if quotation.custom_is_store_pickup and india.is_gst_registered(quotation.company):
			india.keep_pickup_address_clear(quotation)
		else:
			india.use_address_without_gstin(quotation)
	with system_user_session(), skip_auto_item_price():
		quotation.flags.ignore_permissions = True
		return quotation.save()


def copy_purchase_order(sales_order, quotation):
	if quotation.get("commera_is_wholesale") and quotation.get("commera_b2b_po_no"):
		sales_order.po_no = quotation.commera_b2b_po_no
		sales_order.po_date = getdate()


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


def place_order(
	quotation, payment_mode: str, gateway_amount=None, gateway_reference=None, *, gateway_request=None
):
	"""The webhook uses the system language. Keep the cart language for amounts in words and email links."""
	with print_language(quotation.language):
		return place_paid_order(
			quotation, payment_mode, gateway_amount, gateway_reference, gateway_request=gateway_request
		)


def place_paid_order(
	quotation, payment_mode: str, gateway_amount=None, gateway_reference=None, *, gateway_request=None
):
	# No address check: checkout start checked it, and the payment is captured now. A change since gets a note.
	shopper = get_order_shopper(quotation)
	with system_user_session(), skip_auto_item_price():
		changes = keep_accepted_checkout(quotation)
		fix_payment_schedule_dates(quotation)
		quotation.flags.ignore_permissions = True
		quotation.submit()

		sales_order = _make_sales_order(quotation.name, ignore_permissions=True)
		keep_accepted_addresses(sales_order, quotation)
		copy_purchase_order(sales_order, quotation)
		sales_order.custom_ecommerce_payment_mode = payment_mode
		copy_delivery_option_to_order(quotation.name, sales_order)
		set_delivery_date(sales_order)
		fix_payment_schedule_dates(sales_order)
		set_attribution_fields(sales_order)
		sales_order.flags.ignore_permissions = True
		sales_order.insert()
		set_order_access_key(sales_order)
		sales_order.submit()
		note_withdrawn_lines(sales_order, quotation)
		note_checkout_changes(sales_order, changes)

		# A cart discounted to nothing is settled at placement, so it is billed and paid like a charged one.
		paid = flt(gateway_amount) > 0 or get_charge_amount(sales_order) <= 0
		if paid:
			create_sales_invoice(
				sales_order,
				payment_mode,
				flt(gateway_amount),
				gateway_reference,
				gateway_request=gateway_request,
			)

	# Outside the switch: hand ownership to the shopper and log the purchase under their account.
	stamp_order_owner(sales_order, shopper)
	clear_ordered_cart(quotation, shopper)
	log_purchase(sales_order, visitor_user=shopper)
	fire_event("order_placed", "Sales Order", sales_order.name)
	if paid:
		fire_event("order_paid", "Sales Order", sales_order.name)
	provider = "free"
	if payment_mode:
		gateway_settings = frappe.get_cached_value(PROFILE_DOCTYPE, payment_mode, "gateway_settings")
		provider = telemetry.get_provider(gateway_settings)
	telemetry.capture("order_received", {"payment_mode": provider})
	return sales_order


def create_sales_invoice(
	sales_order, payment_mode: str, paid_amount: float, reference_no: str | None, *, gateway_request=None
):
	sales_invoice = make_sales_invoice(sales_order.name, ignore_permissions=True)
	keep_accepted_addresses(sales_invoice, sales_order)
	sales_invoice.flags.ignore_permissions = True
	sales_invoice.insert()
	sales_invoice.submit()
	capture = create_payment_entry(sales_invoice, payment_mode, paid_amount, reference_no)
	if gateway_request and capture:
		gateway_request.db_set("capture_payment_entry", capture.name, update_modified=False)
	return sales_invoice


def create_payment_entry(sales_invoice, payment_mode: str, paid_amount: float, reference_no: str | None):
	"""`paid_amount` is what the gateway charged, in the invoice currency."""
	receipt = convert_invoice_amount(sales_invoice, paid_amount, sales_invoice.party_account_currency)
	if receipt <= 0:
		return None
	outstanding = flt(sales_invoice.outstanding_amount)
	difference = flt(abs(receipt - outstanding), sales_invoice.precision("outstanding_amount"))
	is_settled = difference <= get_rounding_tolerance(sales_invoice)

	mode_of_payment = gateway_mode_of_payment(payment_mode)
	bank = get_default_bank_cash_account(
		sales_invoice.company, "Cash", mode_of_payment=mode_of_payment, fetch_balance=False
	)
	payment_entry = get_payment_entry(
		"Sales Invoice",
		sales_invoice.name,
		party_amount=outstanding if is_settled else min(receipt, outstanding),
		bank_account=bank.get("account"),
		bank_amount=convert_invoice_amount(sales_invoice, paid_amount, bank.get("account_currency")),
	)
	set_payment_receipt(payment_entry, sales_invoice, paid_amount, is_settled)
	payment_entry.mode_of_payment = mode_of_payment
	if reference_no:
		# Load-bearing: refund_on_payment_entry matches a refund Payment Entry back to its gateway session on this.
		payment_entry.reference_no = reference_no
		payment_entry.reference_date = getdate()

	payment_entry.flags.ignore_permissions = True
	payment_entry.insert()
	payment_entry.submit()
	return payment_entry


def get_rounding_tolerance(sales_invoice) -> float:
	"""Up to half a minor unit per converted item row, tax row, total and receipt,
	capped at the drift ERPNext allows a Sales Invoice's GL entries."""
	if sales_invoice.party_account_currency == sales_invoice.currency:
		return 0
	precision = sales_invoice.precision("outstanding_amount")
	row_drift = (len(sales_invoice.items) + len(sales_invoice.taxes) + 2) * 10**-precision / 2
	return min(row_drift, get_debit_credit_allowance(sales_invoice.doctype, precision))


def set_payment_receipt(payment_entry, sales_invoice, paid_amount, is_settled):
	"""Record the whole charge. An overpayment stays unallocated, as a customer advance."""
	if not is_settled:
		payment_entry.paid_amount = convert_invoice_amount(
			sales_invoice, paid_amount, payment_entry.paid_from_account_currency
		)
	receipt = convert_invoice_amount(sales_invoice, paid_amount, payment_entry.paid_to_account_currency)
	if receipt is not None:
		payment_entry.received_amount = receipt
	if payment_entry.paid_from_account_currency == payment_entry.paid_to_account_currency:
		# ERPNext sets received_amount from paid_amount for accounts in the same currency.
		payment_entry.paid_amount = receipt
		payment_entry.set_amounts_in_company_currency()
		difference = flt(
			payment_entry.base_total_allocated_amount - payment_entry.base_received_amount,
			payment_entry.precision("difference_amount"),
		)
		if is_settled and difference:
			add_rounding_deduction(payment_entry, difference)
	payment_entry.set_amounts()


def add_rounding_deduction(payment_entry, amount):
	company = frappe.get_cached_doc("Company", payment_entry.company)
	account = get_rounding_account(company)
	if not account:
		frappe.throw(
			_("Set an Exchange Gain / Loss Account or Round Off Account for {0}").format(company.name)
		)
	payment_entry.append(
		"deductions", {"account": account, "cost_center": company.cost_center, "amount": amount}
	)


def get_rounding_account(company) -> str | None:
	return company.exchange_gain_loss_account or company.round_off_account


def convert_invoice_amount(sales_invoice, amount: float, currency: str | None) -> float | None:
	"""An invoice-currency amount in `currency`, at the invoice's own rate. None for a third currency,
	which ERPNext then converts at its exchange rate."""
	if currency == sales_invoice.currency:
		return flt(amount)
	if currency == sales_invoice.company_currency:
		return flt(
			flt(amount) * flt(sales_invoice.conversion_rate), sales_invoice.precision("outstanding_amount")
		)
	return None


def set_delivery_date(sales_order):
	# ERPNext fills these only for order type "Sales"; drop-ship Purchase Orders copy them into Required By.
	sales_order.delivery_date = sales_order.delivery_date or sales_order.transaction_date or getdate()
	for item in sales_order.items:
		item.delivery_date = item.delivery_date or sales_order.delivery_date


def fix_payment_schedule_dates(doc):
	today = getdate()
	for term in doc.get("payment_schedule", []):
		if term.due_date and term.due_date < today:
			term.due_date = today


@frappe.whitelist(methods=["POST"])
def generate_quotation_for_cart(cart: dict):
	quotation = _get_cart_quotation()
	with checkout_write_lock(quotation):
		return get_quotation_for_cart(get_checkout_cart(cart), quotation)


def _generate_quotation_for_cart(cart: dict, *, defer_save: bool = False):
	cart = get_checkout_cart(cart)
	quotation = _get_cart_quotation()
	if not quotation.is_new():
		validate_cart_is_not_in_checkout(quotation.name)
	return get_quotation_for_cart(cart, quotation, defer_save=defer_save)


def get_checkout_cart(cart: dict) -> dict:
	"""The server cart's ticked lines; the browser's only without a server cart, or when a guest's is empty."""
	cart = frappe.parse_json(cart) or {}
	if (server_cart := get_session_cart()) and (server_cart.lines or not is_guest()):
		cart["items"] = [
			{"variant": {"item_code": item_code}, "qty": qty}
			for item_code, qty in get_quantities_by_item_code(server_cart.get_selected_lines()).items()
		]
	else:
		# Commera Cart checks its own lines; these are summed per item, so only the browser's are checked.
		validate_cart_quantities(cart.get("items", []))
	if len(cart.get("items", [])) < 1:
		frappe.throw(_("Can't checkout with empty cart"))
	validate_stock_available(cart["items"])
	return cart


def validate_cart_quantities(items: list):
	"""A browser cart never passes Commera Cart's checks, and a negative line lowers the charged total."""
	max_line_quantity = get_max_line_quantity()
	for entry in items:
		qty = flt(entry.get("qty"))
		if qty != cint(qty) or not 1 <= qty <= max_line_quantity:
			frappe.throw(_("Each cart line needs a whole quantity from 1 to {0}.").format(max_line_quantity))


def save_guest_cart(
	cart: dict,
	email: str | None,
	*,
	defer_save: bool = False,
	billing_address: dict | None = None,
	existing_quotation=None,
):
	"""Book the browser cart to the customer of the email typed at checkout, creating the cart on first use."""
	validate_guest_checkout_enabled()
	email = cstr(email).strip().lower()
	validate_single_email(email)
	cart = get_checkout_cart(cart)
	cart_key = set_guest_cart_cookie()
	customer_name, contact_name = get_guest_party(email, billing_address=billing_address)

	if existing_quotation is not None:
		quotation = existing_quotation
		set_guest_cart_party(quotation, customer_name, contact_name, email)
	elif cart_name := get_guest_cart_name(cart_key):
		quotation = frappe.get_doc("Quotation", cart_name)
		validate_cart_is_not_in_checkout(cart_name)
		set_guest_cart_party(quotation, customer_name, contact_name, email)
	else:
		quotation = new_cart_quotation(frappe.get_cached_doc("Customer", customer_name), email, contact_name)
		quotation.custom_guest_cart_key = cart_key
	return get_quotation_for_cart(cart, quotation, defer_save=defer_save)


def set_guest_cart_party(quotation, customer_name: str, contact_name: str, email: str):
	if quotation.contact_email == email:
		return
	# Moved rather than replaced: a dropped cart with this email would surface as that account's own cart.
	quotation.update(
		{
			"party_name": customer_name,
			"customer_name": frappe.db.get_value("Customer", customer_name, "customer_name"),
			"contact_person": contact_name,
			"contact_email": email,
			"contact_display": None,
			"contact_mobile": None,
			"customer_address": None,
			"address_display": None,
			"shipping_address_name": None,
			"shipping_address": None,
		}
	)


def get_guest_party(email: str, *, billing_address: dict | None = None) -> tuple[str, str]:
	"""The customer and contact a guest's email already belongs to, else new ones with no User behind them."""
	if customer_contact := get_customer_contact(email):
		return customer_contact

	first_name = cstr((billing_address or {}).get("first_name")).strip()
	last_name = cstr((billing_address or {}).get("last_name")).strip()
	if first_name:
		validate_user_names(first_name, last_name)
		customer_name = " ".join(name for name in (first_name, last_name) if name)
	else:
		first_name = get_placeholder_first_name(email)
		last_name = ""
		customer_name = first_name

	with system_user_session():
		customer, contact = create_party(
			email, customer_name, first_name=first_name, last_name=last_name or None
		)
	return customer.name, contact.name


def get_quotation_for_cart(cart: dict, unsaved_quotation_doc, *, defer_save: bool = False):
	prices = MarketPrices.current()
	ecommerce_warehouse = frappe.get_cached_value(
		"Commera Settings", "Commera Settings", "ecommerce_warehouse"
	)
	apply_market(unsaved_quotation_doc, prices)
	set_attribution_fields(unsaved_quotation_doc)
	unsaved_quotation_doc.items = []
	for item in cart["items"]:
		unsaved_quotation_doc.append(
			"items",
			{
				"item_code": item["variant"]["item_code"],
				"qty": item["qty"],
				"warehouse": ecommerce_warehouse,
			},
		)
	if server_cart := get_session_cart():
		server_cart.update_quotation(unsaved_quotation_doc)
	price_regular_lines(unsaved_quotation_doc, prices)
	if defer_save:
		return unsaved_quotation_doc

	from commera.plugin_events import get_handlers

	if get_handlers("commera_hooks", "cart_fees"):
		save_cart_quotation(unsaved_quotation_doc)
	else:
		with system_user_session(), skip_auto_item_price():
			unsaved_quotation_doc.flags.ignore_permissions = True
			unsaved_quotation_doc.run_method("set_missing_values")
			unsaved_quotation_doc.calculate_taxes_and_totals()
	# The stored option was priced for the old cart, and payment would re-quote it for the new one.
	clear_delivery_option(unsaved_quotation_doc, recalculate=False)
	set_charges(unsaved_quotation_doc)
	return save_cart_quotation(unsaved_quotation_doc)


def set_charges(quotation, *, recalculate: bool = True):
	shipping_rule = frappe.get_cached_value("Commera Settings", "Commera Settings", "shipping_rule")
	if shipping_rule:
		from commera.api.shipping import keep_shipping_rule_last, remove_shipping_rule_row

		remove_shipping_rule_row(quotation)
		# Left off where it does not deliver, so the cart still saves: payment then refuses the cart.
		quotation.shipping_rule = shipping_rule if ships_to_address(quotation, shipping_rule) else None
		keep_shipping_rule_last(quotation)
		if recalculate:
			quotation.calculate_taxes_and_totals()
	apply_plugin_fees(quotation)


def get_charged_preview(quotation):
	"""An unsaved copy carrying the delivery charge payment will apply, which a saved cart may lack."""
	if (
		getattr(quotation.flags, "commera_charges_fresh", False)
		or quotation.custom_is_store_pickup
		or quotation.custom_delivery_option
	):
		return quotation
	from commera.plugin_events import get_handlers

	shipping_rule = frappe.get_cached_value("Commera Settings", "Commera Settings", "shipping_rule")
	if not shipping_rule and not quotation.shipping_rule and not get_handlers("commera_hooks", "cart_fees"):
		return quotation
	preview = frappe.get_doc(quotation.as_dict())
	set_charges(preview)
	return preview


def set_cod_charges(quotation):
	if cod_charge := get_cod_charge(quotation):
		add_cod_charge(quotation, cod_charge, get_charge_account_head())
	# Saved even without a fee: submit keeps the cart's discounts, so this save prices them for cash on delivery.
	quotation.flags.ignore_permissions = True
	quotation.save()


# Guest checkout starts here; it creates at most one Customer per email and is rate limited.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
@retry_on_deadlock
def update_quotation_address(address: dict, cart: dict | None = None):
	address = frappe.parse_json(address)
	if is_guest():
		email = address.get("billing_address", {}).get("email")
		if cart_name := get_guest_cart_name():
			with checkout_write_lock_by_name(cart_name) as quotation:
				quotation = save_guest_cart(
					cart,
					email,
					defer_save=True,
					billing_address=address.get("billing_address"),
					existing_quotation=quotation,
				)
				return save_quotation_address(quotation, address, guarded=True)
		quotation = save_guest_cart(
			cart, email, defer_save=True, billing_address=address.get("billing_address")
		)
		return save_quotation_address(quotation, address)
	else:
		quotation = _get_cart_quotation()
	with checkout_write_lock(quotation):
		return save_quotation_address(quotation, address, guarded=True)


def save_quotation_address(quotation, address: dict, *, guarded: bool = False, include_response: bool = True):
	for part in (address.get("billing_address"), address.get("shipping_address")):
		if part and part.get("phone_number"):
			part["phone_number"] = normalize_phone(part["phone_number"])
		if part and not part.get("is_saved") and part.get("state"):
			part["state"] = normalize_state(part.get("country"), part["state"])
	if not guarded and not quotation.is_new():
		validate_cart_is_not_in_checkout(quotation.name)
	update_quotation_payment_terms_due_date(quotation)
	if address.get("is_store_pickup", False):
		validate_store_pickup(address.get("store_pickup_warehouse"))
		quotation.custom_store = address.get("store_pickup_warehouse")
		quotation.custom_is_store_pickup = True
		# A delivery option picked before store pickup would otherwise still be charged at payment time.
		clear_delivery_option(quotation, recalculate=False)
		set_billing_identity(quotation, address.get("billing_identity"))
		if india.is_gst_registered(quotation.company):
			# GST for a pickup follows the store, so taxes for an earlier delivery address go.
			clear_address_taxes(quotation)
			set_gst_details(quotation, pickup_warehouse=quotation.custom_store)
		apply_market_taxes(quotation, get_document_market(quotation), switched=False)
		# Saving fills the market exchange rate before ERPNext calculates pickup totals.
		save_cart_quotation(quotation)
		quotation.flags.commera_charges_fresh = True

		return get_address_saved_response(quotation) if include_response else None
	quotation.custom_is_store_pickup = False
	quotation.custom_store = ""
	validate_guest_address_is_new(quotation, address)
	validate_saved_addresses_belong_to_party(quotation, address)
	validate_address_countries(quotation, address)

	if address.get("billing_address", {}).get("is_saved"):
		billing_address_name = address.get("billing_address", {}).get("address_id")
	else:
		billing_address_doc = add_billing_address(quotation.party_name, address)
		billing_address_name = billing_address_doc.name

	quotation.customer_address = billing_address_name

	if address.get("shipping_same_as_billing"):
		shipping_address_name = billing_address_name
	elif address.get("shipping_address", {}).get("is_saved"):
		shipping_address_name = address.get("shipping_address", {}).get("address_id")
	else:
		shipping_address_doc = add_shipping_address(quotation.party_name, address)
		shipping_address_name = shipping_address_doc.name

	quotation.shipping_address_name = shipping_address_name
	set_billing_identity(quotation, address.get("billing_identity"))
	clear_delivery_option(quotation, recalculate=False)
	clear_address_taxes(quotation)
	set_gst_details(quotation)
	apply_market_taxes(quotation, get_document_market(quotation), switched=False)
	from commera.plugin_events import get_handlers

	has_fee_hooks = bool(get_handlers("commera_hooks", "cart_fees"))
	needs_pre_calc = bool(
		quotation.is_new()
		or not quotation.company_currency
		or not quotation.conversion_rate
		or has_fee_hooks
		or frappe.get_cached_value("Commera Settings", "Commera Settings", "shipping_rule")
	)
	if needs_pre_calc:
		with system_user_session(), skip_auto_item_price():
			quotation.flags.ignore_permissions = True
			quotation.run_method("set_missing_values")
			quotation.calculate_taxes_and_totals()
	set_charges(quotation, recalculate=has_fee_hooks)
	save_contact_details(quotation, address)
	save_cart_quotation(quotation)
	quotation.flags.commera_charges_fresh = True

	return get_address_saved_response(quotation) if include_response else None


def save_contact_details(quotation, address: dict):
	# Only the account holder edits their own contact; a guest who typed their email must not.
	if quotation.custom_guest_cart_key and get_user_by_email(quotation.contact_email):
		return

	# Locked: Frappe's User.on_update enqueues create_contact, which re-saves this Contact. Right after sign-up,
	# that job saving between this load and the save below would fail the shopper's address step.
	contact = frappe.get_doc("Contact", quotation.contact_person, for_update=True)
	orig_first, orig_last = contact.first_name, contact.last_name
	replace_placeholder_names(quotation, contact, address.get("billing_address", {}))
	dirty = (contact.first_name != orig_first) or (contact.last_name != orig_last)
	existing_phones = {entry.phone for entry in contact.phone_nos}

	billing_phone = address.get("billing_address", {}).get("phone_number")
	if billing_phone and billing_phone not in existing_phones:
		contact.append("phone_nos", {"phone": billing_phone})
		existing_phones.add(billing_phone)
		dirty = True

	shipping_phone = address.get("shipping_address", {}).get("phone_number")
	if shipping_phone and shipping_phone not in existing_phones:
		contact.append("phone_nos", {"phone": shipping_phone})
		dirty = True

	if dirty:
		contact.save(ignore_permissions=True)


def validate_guest_address_is_new(quotation, address: dict):
	# Saved addresses belong to the customer the email is booked to, never to the guest typing it.
	if not quotation.custom_guest_cart_key:
		return
	if address.get("billing_address", {}).get("is_saved") or address.get("shipping_address", {}).get(
		"is_saved"
	):
		raise frappe.PermissionError


def validate_persisted_address_countries(quotation):
	countries = AddressCountries.of(get_document_market(quotation))
	fields = ["customer_address"]
	if not quotation.custom_is_store_pickup:
		fields.append("shipping_address_name")
	for field in fields:
		if address := quotation.get(field):
			countries.validate(frappe.db.get_value("Address", address, "country"))


def validate_address_countries(quotation, address: dict):
	"""Both addresses must be in the cart's market: the shopper switches markets to use another."""
	countries = AddressCountries.of(get_document_market(quotation))
	kinds = ["billing_address"] if address.get("shipping_same_as_billing") else ADDRESS_KINDS
	for kind in kinds:
		values = address.get(kind) or {}
		if not values.get("is_saved"):
			countries.validate(values.get("country"))
		elif country := get_party_address_country(quotation.party_name, values.get("address_id")):
			countries.validate(country)


def validate_saved_addresses_belong_to_party(quotation, address: dict):
	kinds = ["billing_address"] if address.get("shipping_same_as_billing") else ADDRESS_KINDS
	for kind in kinds:
		values = address.get(kind) or {}
		if values.get("is_saved") and not is_party_address(quotation.party_name, values.get("address_id")):
			raise frappe.PermissionError


def is_party_address(party_name: str | None, address_name: str | None) -> bool:
	if not party_name or not address_name:
		return False
	return bool(
		frappe.db.exists(
			"Dynamic Link",
			{
				"parenttype": "Address",
				"parent": address_name,
				"link_doctype": "Customer",
				"link_name": party_name,
			},
		)
	)


def get_party_address_country(party_name: str, address_name: str | None) -> str | None:
	# Only the party's own address: the refusal names its country.
	if is_party_address(party_name, address_name):
		return frappe.db.get_value("Address", address_name, "country")
	return None


def replace_placeholder_names(quotation, contact, billing_address: dict):
	"""Checkout names a new shopper after their email; the billing name is the first real one."""
	shopper_email = quotation.contact_email
	placeholder_name = get_placeholder_first_name(shopper_email)
	first_name = cstr(billing_address.get("first_name")).strip()
	if not first_name or contact.last_name or contact.first_name != placeholder_name:
		return

	last_name = cstr(billing_address.get("last_name")).strip()
	validate_user_names(first_name, last_name)
	full_name = " ".join(name for name in (first_name, last_name) if name)
	contact.first_name = first_name
	contact.last_name = last_name
	quotation.customer_name = full_name

	with system_user_session():
		if shopper := get_user_by_email(shopper_email):
			user = frappe.get_doc("User", shopper)
			if user.first_name == placeholder_name and not user.last_name:
				user.first_name = first_name
				user.last_name = last_name
				user.save(ignore_permissions=True)

		customer = frappe.get_doc("Customer", quotation.party_name)
		if customer.customer_name == placeholder_name:
			customer.customer_name = full_name
			customer.save(ignore_permissions=True)


def get_address_saved_response(quotation) -> dict:
	return {
		"message": _("Addresses updated successfully"),
		"payment_methods": get_checkout_payment_methods(quotation),
		"checkout_summary": get_priced_checkout_summary(quotation),
	}


def set_gst_details(quotation, pickup_warehouse: str | None = None):
	if not india.is_installed():
		return

	india.apply_gst_details(quotation, pickup_warehouse=pickup_warehouse)
	if not pickup_warehouse:
		set_charges(quotation)


# Gateway return page for guests too: validate_reference_owner ties the reference to the caller's cart.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=100, seconds=60 * 60)
@retry_on_deadlock
def confirm_payment(reference_id: str, payment_mode: str | None = None):
	"""Resolve the outcome of a checkout the shopper has just come back from.

	`reference_id` is a Gateway Payment Request (name or gateway session id), or the Quotation for COD.
	"""
	return resolve_checkout_payment(reference_id, payment_mode)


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
	validate_reviewed_checkout(quotation)
	shopper = get_order_shopper(quotation)
	quotation.flags.strict_plugin_fees = True
	update_delivery_charges(quotation)
	validate_cart_hooks(quotation)
	if COD_PAYMENT_MODE not in get_checkout_payment_methods(quotation, strict=True):
		refuse_payment(_("Cash on delivery is not available."), quotation.name)
	quotation.flags.commera_payment_kind = "cod"
	reprice_shipping_discount(quotation)
	with system_user_session(), skip_auto_item_price():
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
		set_attribution_fields(sales_order)
		sales_order.flags.ignore_permissions = True
		sales_order.insert()
		set_order_access_key(sales_order)

	# COD orders count as purchases even while the Sales Order stays draft.
	stamp_order_owner(sales_order, shopper)
	clear_ordered_cart(quotation, shopper)
	log_purchase(sales_order, visitor_user=shopper)
	fire_event("order_placed", "Sales Order", sales_order.name)
	telemetry.capture("order_received", {"payment_mode": "cod"})
	return sales_order


def invoice_cod_order(sales_order_name: str):
	sales_order = frappe.get_doc("Sales Order", sales_order_name)
	if (
		sales_order.order_type != STORE_ORDER_TYPE
		or sales_order.custom_ecommerce_payment_mode != COD_PAYMENT_MODE
		or sales_order.docstatus != 1
		or sales_order.status == "Closed"
	):
		return
	if frappe.db.exists("Sales Invoice Item", {"sales_order": sales_order.name, "docstatus": ["<", 2]}):
		return

	with print_language(sales_order.language), system_user_session(), skip_auto_item_price():
		create_sales_invoice(
			sales_order,
			COD_PAYMENT_MODE,
			flt(sales_order.rounded_total or sales_order.grand_total),
			sales_order.name,
		)
	fire_event("order_paid", "Sales Order", sales_order.name)


def add_billing_address(party_name, address):
	return add_party_address(party_name, address.get("billing_address", {}), "Billing")


def add_shipping_address(party_name, address):
	return add_party_address(party_name, address.get("shipping_address", {}), "Shipping")


def add_party_address(party_name, address: dict, address_type: str):
	values = {
		"address_type": address_type,
		"city": address.get("city"),
		"country": address.get("country"),
		"state": address.get("state"),
		"address_line1": address.get("full_address"),
		"address_line2": address.get("landmark"),
		"pincode": address.get("po_box"),
		"phone": address.get("phone_number"),
		"email_id": address.get("email"),
	}
	values.update(get_plugin_address_values(address))
	return add_customer_address(party_name, values)


def add_customer_address(party_name, values: dict):
	"""`values` are Address fieldnames. Callers own the party: the insert skips Address permissions."""
	if not party_name:
		frappe.throw(_("Cannot save an address without a customer"))
	address_type = values.get("address_type")
	if address_type not in ADDRESS_TYPES:
		frappe.throw(_("Address type must be one of {0}.").format(", ".join(ADDRESS_TYPES)))

	if values.get("phone"):
		values = {**values, "phone": to_ascii_digits(values["phone"])}
	# A Continue retried after a dropped response must not file the same address twice.
	if existing_address := get_party_address(party_name, values):
		return frappe.get_doc("Address", existing_address)

	address_title = get_checkout_address_title(address_type, party_name)
	address_doc = frappe.get_doc({"doctype": "Address", "address_title": address_title, **values})
	# ERPNext resolves a transaction address through Dynamic Link; unlinked addresses are refused.
	address_doc.append("links", {"link_doctype": "Customer", "link_name": party_name})
	address_doc.insert(
		ignore_permissions=True,
		set_name=get_untranslated_address_name(address_doc),
	)
	return address_doc


def get_plugin_address_values(address: dict) -> dict:
	# An unsent field must stay out: as None it would blank the field and join the dedupe filter.
	return {
		fieldname: address.get(fieldname) or None
		for fieldname in get_plugin_fieldnames("Address")
		if fieldname in address
	}


def get_party_address(party_name: str, values: dict) -> str | None:
	filters = [
		["Address", field, "=", value] if value else ["Address", field, "is", "not set"]
		for field, value in values.items()
	]
	filters += [
		["Address", "disabled", "=", 0],
		["Dynamic Link", "link_doctype", "=", "Customer"],
		["Dynamic Link", "link_name", "=", party_name],
	]
	matches = frappe.get_all("Address", filters=filters, pluck="name", order_by="creation desc", limit=1)
	return matches[0] if matches else None


def update_quotation_payment_terms_due_date(quotation):
	today = getdate()
	for term in quotation.get("payment_schedule", []):
		if term.due_date and term.due_date < today:
			term.due_date = today


def validate_store_pickup(warehouse: str | None):
	if not frappe.get_cached_value("Commera Settings", "Commera Settings", "store_pickup_enabled"):
		frappe.throw(_("Store pickup is not available."))

	# Checkout only lists warehouses that have a Shop address, so one without is not a place to send a shopper.
	if warehouse not in get_pickup_warehouses() or not get_pickup_addresses([warehouse]):
		frappe.throw(_("Please select a valid pickup location."))


def update_delivery_charges(quotation, *, persist: bool = True):
	apply_market_taxes(quotation, get_document_market(quotation), switched=False)
	if quotation.custom_is_store_pickup:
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


def validate_delivery_available(quotation):
	if is_delivery_unavailable(quotation):
		# Not refuse_payment: the shopper can fix this, so it is no error to log.
		frappe.throw(
			_("We do not deliver to {0}. Please choose another address.").format(
				_(quotation.get_shipping_address().get("country"))
			),
			title=_("Delivery Not Available"),
		)
