"""The open checkout: who may change it, how it follows the cart, and how it is saved."""

import frappe
from bwh_payments_core.connectors.mpesa.gateway import format_mpesa_phone_for_display
from frappe import _
from frappe.utils.data import cint, flt, now_datetime

from commera.analytics.events import set_attribution_fields
from commera.checkout.approval import withdraw_cod_approval
from commera.checkout.delivery import find_option, get_shipping_phone
from commera.checkout.guest import is_guest
from commera.checkout.item_price_guard import skip_auto_item_price
from commera.checkout.prices import apply_market, is_priced_in, price_regular_lines
from commera.checkout.quotation import get_cart_quotation, get_open_cart_quotation_meta
from commera.checkout.refusals import refuse_paid_cart, refuse_payment
from commera.checkout.stock import validate_items_listed, validate_stock_available
from commera.checkout.totals import (
	apply_delivery_option,
	clear_delivery_option,
	set_charges,
)
from commera.commera.doctype.commera_cart.commera_cart import (
	get_max_line_quantity,
	get_quantities_by_item_code,
	get_session_cart,
	parse_attributes,
)
from commera.commera_payment_gateways.connectors import is_phone_collected
from commera.gift_cards.checkout import is_digital_only_doc
from commera.gift_cards.redemption import release_holds_for_payment_request
from commera.localization.market_prices import MarketPrices
from commera.platform import telemetry
from commera.platform.session import system_user_session
from commera.plugins.hooks import get_handlers
from commera.sdk.format import isolate_left_to_right
from commera.taxes.regional import india


def cart_needs_refresh(quotation, *, for_update: bool = True) -> bool:
	server_cart = get_session_cart(for_update=for_update)
	if quotation.is_new() or not server_cart:
		return False
	if not is_priced_in(quotation, MarketPrices.current()):
		return True
	quotation_lines = [row for row in quotation.items if not row.is_free_item]
	return parse_attributes(server_cart.attributes) != parse_attributes(
		quotation.custom_cart_attributes
	) or checkout_quantities(server_cart.get_selected_lines(), "attributes") != checkout_quantities(
		quotation_lines, "custom_line_attributes"
	)


def checkout_quantities(rows, field):
	quantities = {}
	for row in rows:
		key = (row.item_code, tuple(sorted(parse_attributes(row.get(field)).items())))
		quantities[key] = quantities.get(key, 0) + cint(row.qty)
	return quantities


def rebuild_changed_checkout(quotation) -> str:
	if not cart_needs_refresh(quotation, for_update=False):
		return "unchanged"
	try:
		released = validate_cart_is_not_in_checkout(quotation.name)
	except frappe.ValidationError:
		frappe.clear_last_message()
		return "unchanged"
	lock_quotation(quotation)
	try:
		recheck_cart_checkout(quotation, released)
	except frappe.ValidationError:
		frappe.clear_last_message()
		return "unchanged"
	if not cart_needs_refresh(quotation):
		return "unchanged"
	if not get_session_cart().get_selected_lines():
		return "empty"
	fill_from_cart(quotation)
	return "refreshed"


def lock_quotation(quotation):
	if not quotation.is_new():
		quotation.flags.for_update = True
		quotation.reload()


def lock_for_edit(quotation, *, allow_submitted: bool = False):
	"""Lock a cart, given as a document or a name, until the transaction ends. Refused while a payment is open."""
	# Every cart edit locks in this order: payment requests, Quotation, Commera Cart.
	# The paid hook holds its request while it waits for the Quotation, so payments resolve first.
	if isinstance(quotation, str):
		released = validate_cart_is_not_in_checkout(quotation)
		quotation = frappe.get_doc("Quotation", quotation, for_update=True)
	else:
		released = set() if quotation.is_new() else validate_cart_is_not_in_checkout(quotation.name)
		lock_quotation(quotation)
	recheck_cart_checkout(quotation, released, allow_submitted=allow_submitted)
	return quotation


def lock_for_payment(quotation, *, allow_submitted: bool = False) -> list:
	"""Lock a cart to start a payment, in the order of `lock_for_edit`. Returns its pending payment requests.
	They stay open until the new payment is valid: see release_cart_payment_requests."""
	pending_requests = (
		[] if quotation.is_new() else get_pending_cart_payment_requests(quotation.name, for_update=True)
	)
	lock_quotation(quotation)
	recheck_cart_checkout(
		quotation, {request.name for request in pending_requests}, allow_submitted=allow_submitted
	)
	return pending_requests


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
			release_holds_for_payment_request(payment_request.name)
			released.add(payment_request.name)
			continue
		if payment_request.status == "Paid":
			if keep_synced_payment:
				# Keep the order placed by the paid hook when this checkout refuses to start.
				frappe.db.commit()  # nosemgrep: frappe-manual-commit
			refuse_paid_cart()
		frappe.throw(get_payment_in_progress_message(payment_request), title=_("Checkout In Progress"))

	return released


def recheck_cart_checkout(quotation, allowed_pending: set[str], *, allow_submitted: bool = False):
	"""`allow_submitted`: a sent wholesale quote is submitted before it is paid."""
	if quotation.is_new():
		return
	if quotation.docstatus != 0 and not allow_submitted:
		refuse_paid_cart()

	requests = get_current_cart_payment_requests(quotation.name)
	if any(request.status == "Paid" for request in requests):
		refuse_paid_cart()
	for request in requests:
		# This can include uncommitted cancellations or rows already locked for payment start.
		if request.name in allowed_pending:
			continue
		if request.get("source_doctype") in (
			"Commera Discount Hold",
			"Commera Stock Hold",
		) and not frappe.db.exists(
			request.source_doctype, {"name": request.name, "gateway_payment_request": ("is", "not set")}
		):
			continue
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
		# Plain SQL: on Frappe 16, get_values() of any connection reads through frappe.db and its old snapshot.
		# A discount or stock hold without a request is a payment whose gateway has not answered yet.
		now = now_datetime()
		return connection.sql(
			"""select name, status, gateway, customer_phone, 'Gateway Payment Request' as source_doctype
			from `tabGateway Payment Request`
			where ref_doctype = 'Quotation' and ref_docname = %s and status in ('Paid', 'Pending')
			union all
			select name, 'Pending', null, null, 'Commera Discount Hold' as source_doctype
			from `tabCommera Discount Hold`
			where quotation = %s and gateway_payment_request is null and expires_at > %s
			union all
			select name, 'Pending', null, null, 'Commera Stock Hold' as source_doctype
			from `tabCommera Stock Hold`
			where quotation = %s and gateway_payment_request is null and expires_at > %s""",
			(quotation_name, quotation_name, now, quotation_name, now),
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


def open_from_cart():
	"""The shopper's locked checkout with the lines ticked in the cart now, or a new one. Not saved yet."""
	meta = get_open_cart_quotation_meta(["name"])
	quotation = lock_for_edit(meta.name) if meta else None
	cart = get_checkout_cart({})
	return get_quotation_for_cart(cart, quotation or get_cart_quotation(), defer_save=True)


def fill_from_cart(quotation, browser_cart: dict | None = None):
	withdraw_cod_approval(quotation)
	return get_quotation_for_cart(get_checkout_cart(browser_cart or {}), quotation)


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
		# A browser cart can name any item code; a published product must sell it.
		validate_items_listed(entry.get("variant", {}).get("item_code") for entry in cart.get("items", []))
	if len(cart.get("items", [])) < 1:
		frappe.throw(_("Can't checkout with empty cart"))
	validate_stock_available(cart["items"])
	return cart


def validate_cart_quantities(items: list):
	"""A browser cart never passes Commera Cart's checks, and a negative line lowers the charged total."""
	max_line_quantity = get_max_line_quantity()
	totals = {}
	for entry in items:
		qty = flt(entry.get("qty"))
		if qty != cint(qty) or not 1 <= qty <= max_line_quantity:
			frappe.throw(_("Each cart line needs a whole quantity from 1 to {0}.").format(max_line_quantity))
		if item_code := entry.get("variant", {}).get("item_code"):
			totals[item_code] = totals.get(item_code, 0) + cint(qty)
			if totals[item_code] > max_line_quantity:
				frappe.throw(_("You can add at most {0} of an item.").format(max_line_quantity))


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


def choose_delivery_option(quotation, delivery_option: str | None, *, follow_cart: bool = False):
	"""Save the shopper's choice at a fresh quote, or clear it. `follow_cart` first takes the cart's new lines."""
	quotation = lock_for_edit(quotation)
	withdraw_cod_approval(quotation)
	if follow_cart and cart_needs_refresh(quotation):
		fill_from_cart(quotation)
	if not delivery_option:
		clear_delivery_option(quotation, recalculate=False)
		save_cart_quotation(quotation)
		return quotation

	if quotation.custom_is_store_pickup:
		frappe.throw(_("This order is a store pickup, so it has no delivery option."))
	if is_digital_only_doc(quotation):
		frappe.throw(_("Digital orders do not require a delivery option."))

	option = find_option(quotation, delivery_option)
	if option.get("phone_required") and not get_shipping_phone(quotation):
		frappe.throw(_("{0} needs a phone number on the shipping address.").format(option["title"]))
	apply_delivery_option(quotation, option, recalculate=bool(get_handlers("commera_hooks", "cart_fees")))
	save_cart_quotation(quotation)
	quotation.flags.commera_charges_fresh = True
	return quotation


def reset_delivery_option(quotation) -> bool:
	"""Checkout opens with no delivery option chosen, so the cart must not keep billing the last one.
	A cart that a shopper is paying for in another tab stays as it is."""
	lock_quotation(quotation)
	if not quotation.is_new() and (
		quotation.docstatus != 0
		or get_open_gateway_payment_request(quotation.name)
		or get_current_cart_payment_requests(quotation.name)
	):
		return False
	clear_delivery_option(quotation)
	set_charges(quotation)
	save_cart_quotation(quotation)
	withdraw_cod_approval(quotation)
	return True
