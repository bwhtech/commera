# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from bwh_payments_core.currency import get_minor_unit_exponent
from erpnext.accounts.utils import unlink_ref_doc_from_payment_entries
from frappe import _
from frappe.query_builder import Case
from frappe.query_builder.functions import Coalesce, NullIf
from frappe.utils import cint, cstr, flt, sha256_hash
from pypika.terms import Criterion, ExistsCriterion, Function

from commera.checkout.charges import get_charge_amount
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.commera_payment_gateways.doctype.gateway_payment_request.gateway_payment_request import (
	read_gateway_refunds,
)
from commera.commera_payment_gateways.payment_entry import (
	is_manual_refund_gateway,
	read_gateway_requests,
	read_order_gateway_requests,
	refund_gateway,
)
from commera.events.catalog_events import on_sales_order_stock_reservation
from commera.events.order_events import fire_order_refunded
from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE, ensure_gift_card_accounting
from commera.gift_cards.queries import get_currency_precision
from commera.gift_cards.refunds import (
	credit_gift_card_for_refund,
	get_expired_card_refund_message,
	get_order_purchased_gift_card_context,
	get_used_gift_cards_refusal,
	issue_refund_gift_card,
	read_gift_card_receipt_map,
	read_order_gift_card_capture_entries,
	resolve_and_lock_purchased_gift_cards_for_refund,
	revoke_purchased_gift_cards_for_refund,
	validate_and_lock_purchased_gift_cards,
)
from commera.gift_cards.settings import is_gift_cards_enabled
from commera.orders.cancellation import (
	can_cancel_order,
	is_being_prepared,
	validate_can_cancel,
	validate_shoppers_order,
)
from commera.orders.invoicing import create_monetary_credit_note
from commera.orders.payments import (
	REFUND_ORDER_REMARK_PREFIX,
	can_record_payment,
	convert_amount,
	gateway_base_rate,
	get_refund_entry_original,
	group_receipt_payments,
	payment_amount_in,
	read_orders_payments_batch,
	read_refund_entries,
	read_refunds_by_request,
	refund_receipt_groups,
	refund_receipt_key,
	require_payment_permission,
	settle_receipt_group,
)
from commera.orders.status import get_fulfilment_status, update_sales_order_ecommerce_status
from commera.orders.totals import get_rounded_or_grand_total
from commera.platform import telemetry
from commera.platform.db import latest_committed_reads
from commera.platform.session import system_user_session
from commera.sdk import STORE_ORDER_TYPE
from commera.storefront.cache import bump_stock


def cancel_shopper_order(order_id: str):
	# Before any lock: another shopper's order would wait on its rows and reveal its status.
	validate_shoppers_order(order_id)
	try:
		cancel_order(order_id)
	except (frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError):
		raise
	except Exception as error:
		frappe.throw(
			_(
				"We couldn't cancel order {0} right now. Your order hasn't been changed — please try again or contact the store."
			).format(order_id)
		) from error


def cancel_order(order_id: str, *, by_staff: bool = False, expected_version: str | None = None):
	with latest_committed_reads():
		gateway_requests = lock_receipt_gateway_requests(order_id)
		quotations = frappe.db.get_values(
			"Sales Order Item", {"parent": order_id}, "prevdoc_docname", pluck=True
		)
		if names := sorted({name for name in quotations if name}):
			frappe.db.get_values("Quotation", {"name": ["in", names]}, "name", for_update=True)
		order_doc = frappe.get_doc("Sales Order", order_id, for_update=True)
		validate_can_cancel(order_doc, check_owner=not by_staff)
		invoice_names = read_order_invoice_names(order_id, for_update=True)
		if shares_invoice_with_another_order(order_id, invoice_names, for_update=True):
			frappe.throw(
				_("This order shares an invoice with another order. Contact the store to cancel it.")
			)
		if order_doc.custom_ecommerce_payment_mode == COD_PAYMENT_MODE:
			refund_status = get_refund_status(order_id, for_update=True, gateway_requests=gateway_requests)
			if has_unrefunded_payment(order_id, refund_status, for_update=True):
				frappe.throw(
					_("Refund the payment recorded on this order before you cancel it.")
					if by_staff
					else _("Contact the store to cancel this order and arrange a manual refund.")
				)

	cancelling = False
	try:
		purchased_cards = validate_and_lock_purchased_gift_cards(order_id)
		refund_plan = None
		if order_doc.custom_ecommerce_payment_mode != "COD":
			refund_plan = get_multi_tender_refund_plan(
				order_id,
				gateway_requests=gateway_requests,
				cancelling=True,
				expected_version=expected_version,
			)
			if refund_plan and by_staff:
				require_payment_permission(order_id)

		if invoice_names:
			cancel_order_invoices(invoice_names)
			order_doc.reload()

		order_doc.flags.ignore_permissions = True
		order_doc.flags.cancellation_refund = sum(leg["amount"] for leg in refund_plan or ())
		cancelling = True
		# Ownership is checked above. ERPNext's get_item_details checks Item permission directly on
		# submit, which a shopper lacks and ignore_permissions does not reach.
		with system_user_session():
			if order_doc.docstatus == 1:
				order_doc.cancel()
			elif order_doc.docstatus == 0:
				order_doc.submit()
				order_doc.reload()
				order_doc.cancel()
		cancelling = False
		# The on_cancel hook only enqueues this, so the page would reload onto the old status.
		update_sales_order_ecommerce_status(order_id)

		if purchased_cards:
			revoke_purchased_gift_cards_for_refund(order_id, purchased_cards, reverse_invoice_gl=False)

		if refund_plan:
			execute_refund_plan(order_id, refund_plan, gateway_requests=gateway_requests[2])
	except Exception as error:
		# A refusal from the order's own cancel (an app's before_cancel) is meant for the user, not a bug.
		if not (cancelling and isinstance(error, frappe.ValidationError)):
			frappe.log_error(
				title="Order cancellation failed", reference_doctype="Sales Order", reference_name=order_id
			)
		raise


def close_refunded_order(order_id: str):
	save_point = "close_refunded_order"
	frappe.db.savepoint(save_point)
	try:
		if not is_open_and_unshipped(frappe.get_doc("Sales Order", order_id)):
			return
		with latest_committed_reads():
			gateway_requests = lock_receipt_gateway_requests(order_id)
			order = frappe.get_doc("Sales Order", order_id, for_update=True)
			if not is_refunded_before_shipping(order, gateway_requests):
				return
			with system_user_session():
				order.cancel_stock_reservation_entries(notify=False)
				order.reload()
				order.update_status("Closed")
		on_sales_order_stock_reservation(order)
		bump_stock()
	except frappe.QueryDeadlockError:
		raise
	except Exception:
		frappe.db.rollback(save_point=save_point)
		frappe.log_error(
			title="Refunded order not closed", reference_doctype="Sales Order", reference_name=order_id
		)


def is_open_and_unshipped(order, *, for_update=False) -> bool:
	return not (
		order.docstatus != 1
		or order.order_type != STORE_ORDER_TYPE
		or order.status in ("Closed", "Completed")
		or any(row.delivered_by_supplier and flt(row.ordered_qty) for row in order.items)
		or is_being_prepared(order.name, for_update=for_update)
		or get_fulfilment_status(order.name) != "Order Received"
	)


def is_refunded_before_shipping(order, gateway_requests) -> bool:
	if not is_open_and_unshipped(order, for_update=True):
		return False
	refund_status = get_refund_status(order.name, for_update=True, gateway_requests=gateway_requests)
	return bool(
		refund_status["fully_refunded"]
		and not refund_status["pending"]
		and refund_status["amount_refunded"] >= get_charge_amount(order) - 0.01
	)


def shares_invoice_with_another_order(order_id, invoice_names, *, for_update=False) -> bool:
	if not invoice_names:
		return False
	# A cancellation of another order may already hold its invoice items.
	invoiced_orders = frappe.db.get_values(
		"Sales Invoice Item",
		{"parent": ["in", invoice_names]},
		"sales_order",
		pluck=True,
		for_update=for_update,
		wait=not for_update,
	)
	return any(name and name != order_id for name in invoiced_orders)


def has_unrefunded_payment(order_id: str, refund_status: dict, *, for_update=False) -> bool:
	return refund_status["pending"] or (
		not refund_status["fully_refunded"] and bool(get_order_payments(order_id, for_update=for_update))
	)


def get_staff_cancellation(order_id: str, refund_status: dict) -> dict | None:
	order = frappe.get_doc("Sales Order", order_id)
	if (
		not frappe.has_permission("Sales Order", doc=order, ptype="submit")
		or not can_cancel_order(order, check_owner=False)
		or shares_invoice_with_another_order(order_id, read_order_invoice_names(order_id))
	):
		return None

	purchased_cards = get_order_purchased_gift_card_context(
		order_id, refund_status["total_refundable"], currency=order.currency
	)["purchased_gift_cards"]
	if any(line["is_used"] for line in purchased_cards):
		return None

	if order.custom_ecommerce_payment_mode == COD_PAYMENT_MODE:
		if has_unrefunded_payment(order_id, refund_status):
			return None
		total = 0.0
	elif refund_status["pending"]:
		return None
	elif is_cancelled_without_refund(order_id, refund_status):
		total = 0.0
	elif (
		not refund_status["can_refund"]
		or is_partly_refundable(refund_status)
		or pays_back_through_manual_gateway(refund_status)
		or not can_record_payment(order_id)
	):
		return None
	else:
		total = refund_status["total_refundable"]

	gateway_share = min(total, refund_status["gateway_refundable"])
	return {
		"version": refund_status["version"],
		"fully_refunded": refund_status["fully_refunded"],
		"gateway_refund": 0.0 if refund_status["manual"] else gateway_share,
		"manual_refund": gateway_share if refund_status["manual"] else 0.0,
		"gift_card_refund": flt(total - gateway_share, get_refund_precision(order.currency)),
		"disables_gift_cards": bool(purchased_cards),
	}


def is_cancelled_without_refund(order_id: str | None, refund_status: dict) -> bool:
	return refund_status["fully_refunded"] or bool(
		not refund_status["can_refund"] and order_id and is_nothing_due(order_id)
	)


def is_partly_refundable(refund_status: dict) -> bool:
	return bool(
		refund_status.get("reissue_tenders")
		or refund_status["total_refundable"] < refund_status["remaining_captured"]
	)


def pays_back_through_manual_gateway(refund_status: dict) -> bool:
	return refund_status["manual"] and is_manual_refund_gateway(
		frappe.db.get_value("Payment Entry", refund_status["receipt"], "mode_of_payment")
	)


def read_order_invoice_names(order_id, *, for_update=False):
	return sorted(
		set(
			frappe.db.get_values(
				"Sales Invoice Item",
				{"sales_order": order_id, "docstatus": 1},
				"parent",
				pluck=True,
				for_update=for_update,
			)
		)
	)


def cancel_sales_invoice(invoice_name: str):
	sales_invoice = frappe.get_doc("Sales Invoice", invoice_name, for_update=True)
	unlink_ref_doc_from_payment_entries(sales_invoice)
	sales_invoice.flags.ignore_permissions = True
	sales_invoice.cancel()


def cancel_order_invoices(invoice_names):
	with latest_committed_reads(), system_user_session():
		for invoice_name in invoice_names:
			cancel_sales_invoice(invoice_name)


def get_refund_precision(currency: str | None) -> int:
	"""The order's own precision, widened for a currency with three or more decimals."""
	precision = cint(frappe.get_precision("Sales Order", "grand_total", currency))
	exponent = get_minor_unit_exponent(currency) if currency else 0
	return max(precision, exponent) if exponent > 2 else precision


def resolve_refund_amount(
	refundable_amount: float, amount: float | None, currency: str | None = None
) -> float:
	"""Clamp a requested refund to what the order still owes back. Only `None` means "the balance":
	a non-numeric post coerces to 0, and `or` would read that as unspecified and pay out the max."""
	precision = get_refund_precision(currency)
	refundable_amount = flt(refundable_amount, precision)
	refund_amount = refundable_amount if amount is None else flt(amount, precision)

	if refund_amount <= 0 or refund_amount > refundable_amount:
		frappe.throw(_("Refund amount must be between 0 and {0}.").format(refundable_amount))

	return refund_amount


def refund_order(
	order_id: str,
	amount: float | None = None,
	*,
	expected_version: str | None = None,
	gateway_amount: float | None = None,
	gift_card_allocations: list | str | None = None,
	refund_as_gift_card: int | bool = 0,
	sales_order_items: list[str] | str | None = None,
) -> dict:
	"""Execute single-tender, split-tender, or refund-as-new-gift-card refunds atomically."""
	with latest_committed_reads():
		gateway_requests = lock_receipt_gateway_requests(order_id)
		frappe.db.get_value("Sales Order", order_id, "name", for_update=True)

	if cint(refund_as_gift_card):
		return _refund_order_as_gift_card(
			order_id,
			amount,
			gateway_requests=gateway_requests,
			expected_version=expected_version,
			gateway_amount=gateway_amount,
			gift_card_allocations=gift_card_allocations,
			sales_order_items=sales_order_items,
		)

	refund_status, refund_plan = _plan_refund_execution(
		order_id,
		amount,
		gateway_requests=gateway_requests,
		expected_version=expected_version,
		gateway_amount=gateway_amount,
		gift_card_allocations=gift_card_allocations,
	)
	precision = get_currency_precision(refund_status["currency"])
	planned_amount = flt(sum(leg["amount"] for leg in refund_plan), precision)
	purchased_cards = resolve_and_lock_purchased_gift_cards_for_refund(
		order_id,
		planned_amount,
		refund_status["total_refundable"],
		currency=refund_status["currency"],
		sales_order_items=sales_order_items,
	)
	result = execute_refund_plan(order_id, refund_plan, gateway_requests=gateway_requests[2])
	if purchased_cards:
		disabled_cards, credit_note = revoke_purchased_gift_cards_for_refund(
			order_id, purchased_cards, reverse_invoice_gl=True
		)
		result["disabled_purchased_cards"] = disabled_cards
		if credit_note:
			result["credit_note"] = credit_note
	return result


def _refund_order_as_gift_card(
	order_id: str,
	amount: float | None,
	*,
	gateway_requests,
	expected_version: str | None,
	gateway_amount: float | None,
	gift_card_allocations: list | str | None,
	sales_order_items: list[str] | str | None,
) -> dict:
	if gateway_amount is not None or gift_card_allocations is not None:
		frappe.throw(_("Cannot combine refund as gift card with explicit tender amounts."))
	if not is_gift_cards_enabled():
		frappe.throw(_("Enable gift cards in settings before refunding as a gift card."))

	refund_status, planned_legs = _plan_refund_execution(
		order_id,
		amount,
		gateway_requests=gateway_requests,
		expected_version=expected_version,
		as_new_gift_card=True,
	)
	precision = get_currency_precision(refund_status["currency"])
	target_amount = flt(sum(leg["amount"] for leg in planned_legs), precision)
	purchased_cards = resolve_and_lock_purchased_gift_cards_for_refund(
		order_id,
		target_amount,
		refund_status["total_refundable"],
		currency=refund_status["currency"],
		sales_order_items=sales_order_items,
	)

	order = frappe.get_doc("Sales Order", order_id)
	accounts = ensure_gift_card_accounting(order.company)
	liability_account = accounts["liability_account"]

	disabled_cards: list[str] = []
	credit_note_name = None
	disabled_credit_note_total = 0.0
	if purchased_cards:
		disabled_cards, credit_note_name = revoke_purchased_gift_cards_for_refund(
			order_id, purchased_cards, reverse_invoice_gl=True
		)
		if credit_note_name:
			credit_note_doc = frappe.get_doc("Sales Invoice", credit_note_name)
			disabled_credit_note_total = abs(flt(get_charge_amount(credit_note_doc), precision))

	remaining_note_amount = max(flt(target_amount - disabled_credit_note_total, precision), 0.0)
	if remaining_note_amount > 0:
		monetary_note = create_monetary_credit_note(order, remaining_note_amount)
		credit_note_name = monetary_note or credit_note_name

	payment_entries = [
		submit_refund_payment_entry(
			order.name,
			leg["capture"],
			get_receipt_amount(leg),
			mode_of_payment=GIFT_CARD_PAYMENT_MODE,
			paid_from=liability_account,
			emit_telemetry=False,
		)
		for leg in planned_legs
	]
	issued_gift_card = issue_refund_gift_card(
		order,
		target_amount,
		payment_entry=payment_entries[0] if payment_entries else None,
	)
	telemetry.capture("refund_issued")
	return {
		"payment_entry": payment_entries[0] if payment_entries else None,
		"payment_entries": payment_entries,
		"gateway_payment_entry": None,
		"gift_card_refunds": [],
		"issued_gift_card": issued_gift_card,
		"credit_note": credit_note_name,
		"disabled_purchased_cards": disabled_cards,
		"total_refunded": target_amount,
	}


def validate_refund_status_for_execution(
	refund_status: dict,
	*,
	order_id: str | None = None,
	cancelling: bool = False,
	expected_version: str | None = None,
) -> bool:
	"""Validate refund status before planning payouts; returns False when cancellation needs no payout."""
	if expected_version is not None and expected_version != refund_status.get("version"):
		frappe.throw(_("This refund has changed. Review the latest balance and try again."))
	if cancelling:
		if refund_status["pending"]:
			frappe.throw(_("A refund is pending for this order. Try cancelling again when it settles."))
		if is_cancelled_without_refund(order_id, refund_status):
			return False
		# A cancellation pays back the original tenders, and an expired gift card takes no money back.
		if is_partly_refundable(refund_status):
			frappe.throw(_("This order cannot be fully refunded online. Contact the store to cancel it."))
	if not refund_status["can_refund"]:
		frappe.throw(
			_("This order cannot be refunded. {0}").format(refund_status["reason"])
			if refund_status["reason"] != _("This order cannot be refunded.")
			else refund_status["reason"]
		)
	return True


def get_multi_tender_refund_plan(
	order_id: str,
	amount: float | None = None,
	*,
	gateway_requests,
	cancelling: bool = False,
	expected_version: str | None = None,
	gateway_amount: float | None = None,
	gift_card_allocations: list | str | None = None,
) -> list[dict] | None:
	"""Plan single-tender or split-tender reversals while holding gateway and Sales Order locks."""
	_status, planned = _plan_refund_execution(
		order_id,
		amount,
		gateway_requests=gateway_requests,
		cancelling=cancelling,
		expected_version=expected_version,
		gateway_amount=gateway_amount,
		gift_card_allocations=gift_card_allocations,
	)
	return planned


def _plan_refund_execution(
	order_id: str,
	amount: float | None = None,
	*,
	gateway_requests,
	cancelling: bool = False,
	expected_version: str | None = None,
	gateway_amount: float | None = None,
	gift_card_allocations: list | str | None = None,
	as_new_gift_card: bool = False,
) -> tuple[dict, list[dict] | None]:
	with latest_committed_reads():
		refund_status = get_refund_status(order_id, for_update=True, gateway_requests=gateway_requests)
		if not validate_refund_status_for_execution(
			refund_status, order_id=order_id, cancelling=cancelling, expected_version=expected_version
		):
			return refund_status, None

		legs = allocate_refund_legs(
			refund_status,
			amount=amount,
			gateway_amount=gateway_amount,
			gift_card_allocations=gift_card_allocations,
			as_new_gift_card=as_new_gift_card,
		)
		payment_entry_names = sorted({cstr(leg["payment_entry"]) for leg in legs})
		captures = {
			cstr(row.name): row
			for row in frappe.db.get_values(
				"Payment Entry",
				{"name": ("in", payment_entry_names)},
				[
					"name",
					"mode_of_payment",
					"party_type",
					"party",
					"company",
					"paid_from",
					"paid_to",
					"reference_no",
					"paid_from_account_currency",
					"paid_to_account_currency",
				],
				as_dict=True,
				for_update=True,
			)
		}

	planned: list[dict] = []
	for leg in legs:
		capture = captures[cstr(leg["payment_entry"])]
		if cancelling and leg["kind"] == "gateway" and is_manual_refund_gateway(capture.mode_of_payment):
			frappe.throw(_("Contact the store to cancel this order and arrange a manual refund."))
		if capture.paid_from_account_currency != capture.paid_to_account_currency:
			frappe.throw(_("This payment crossed currencies; refund it from the accounts desk instead."))
		planned.append({**leg, "capture": capture, "cancelling": cancelling})
	return refund_status, planned


def allocate_refund_legs(
	refund_status: dict,
	*,
	amount: float | None = None,
	gateway_amount: float | None = None,
	gift_card_allocations: list | str | None = None,
	as_new_gift_card: bool = False,
) -> list[dict]:
	currency = refund_status["currency"]
	precision = get_refund_precision(currency)
	tenders = refund_status["tenders"]
	if as_new_gift_card:
		# Money from an expired card can only leave this way, so it goes first.
		tenders = [*refund_status.get("reissue_tenders", ()), *tenders]
	gateway_tenders = [tender for tender in tenders if tender["kind"] == "gateway"]
	gift_card_tenders_by_card = {
		cstr(tender["gift_card"]): tender for tender in tenders if tender["kind"] == "gift_card"
	}

	has_explicit_split = gateway_amount is not None or gift_card_allocations is not None
	if not has_explicit_split:
		remaining = resolve_refund_amount(refund_status["total_refundable"], amount, currency)
		legs: list[dict] = []
		for tender in tenders:
			if remaining <= 0:
				break
			share = flt(min(remaining, flt(tender["refundable"], precision)), precision)
			if share <= 0:
				continue
			legs.append({**tender, "amount": share})
			remaining = flt(remaining - share, precision)
		if remaining > 0 and (reissue_tenders := refund_status.get("reissue_tenders")):
			refuse_expired_card_refund(refund_status, reissue_tenders[0]["gift_card"])
		return legs

	legs = []
	requested_gateway = flt(gateway_amount, precision) if gateway_amount is not None else 0.0
	if requested_gateway < 0:
		frappe.throw(_("Gateway refund amount cannot be negative."))
	if requested_gateway > flt(refund_status["gateway_refundable"], precision):
		frappe.throw(
			_("Gateway refund amount cannot exceed {0}.").format(
				flt(refund_status["gateway_refundable"], precision)
			)
		)
	if requested_gateway > 0:
		gateway_remaining = requested_gateway
		for tender in gateway_tenders:
			if gateway_remaining <= 0:
				break
			share = flt(min(gateway_remaining, flt(tender["refundable"], precision)), precision)
			if share > 0:
				legs.append({**tender, "amount": share})
				gateway_remaining = flt(gateway_remaining - share, precision)

	parsed_gift_cards = (
		frappe.parse_json(gift_card_allocations)
		if isinstance(gift_card_allocations, str)
		else (gift_card_allocations or [])
	)
	if parsed_gift_cards and not isinstance(parsed_gift_cards, list):
		frappe.throw(_("Gift card refund allocations must be a list."))
	seen_cards: set[str] = set()
	for entry in parsed_gift_cards:
		if not isinstance(entry, dict):
			frappe.throw(_("Each gift card refund allocation must be an object."))
		gift_card_name = cstr(entry.get("gift_card")).strip()
		gift_card_amount = flt(entry.get("amount"), precision)
		if gift_card_name in seen_cards:
			frappe.throw(_("Duplicate gift card {0} in refund allocation.").format(gift_card_name))
		seen_cards.add(gift_card_name)
		tender = gift_card_tenders_by_card.get(gift_card_name)
		if not tender:
			refuse_expired_card_refund(refund_status, gift_card_name)
			frappe.throw(_("Gift card {0} was not redeemed on this order.").format(gift_card_name))
		if gift_card_amount < 0 or gift_card_amount > flt(tender["refundable"], precision):
			frappe.throw(
				_("Gift card {0} refund amount must be between 0 and {1}.").format(
					gift_card_name, flt(tender["refundable"], precision)
				)
			)
		if gift_card_amount > 0:
			legs.append({**tender, "amount": gift_card_amount})

	total_planned = flt(sum(leg["amount"] for leg in legs), precision)
	if total_planned <= 0 or total_planned > flt(refund_status["total_refundable"], precision):
		frappe.throw(_("Refund amount must be between 0 and {0}.").format(refund_status["total_refundable"]))
	if amount is not None and flt(amount, precision) != total_planned:
		frappe.throw(_("Requested refund total does not match the sum of tender amounts."))
	return legs


def refuse_expired_card_refund(refund_status: dict, gift_card_name: str) -> None:
	for card in refund_status["gift_cards"]:
		if card["gift_card"] == gift_card_name and card["is_expired"]:
			frappe.throw(get_expired_card_refund_message(card["last_characters"]))


def get_receipt_amount(leg: dict) -> float:
	"""A refund leg in the currency of the receipt it reverses."""
	currency = leg["capture"].paid_from_account_currency
	return flt(leg["amount"] * leg["conversion"], get_currency_precision(currency))


def execute_refund_plan(order_id: str, planned_legs: list[dict], *, gateway_requests=()) -> dict:
	payment_entries: list[str] = []
	gateway_payment_entry = None
	gift_card_refunds: list[dict] = []
	total_refunded = sum(leg["amount"] for leg in planned_legs)
	currency = frappe.db.get_value("Sales Order", order_id, "currency")

	gateway_legs = [leg for leg in planned_legs if leg["kind"] == "gateway"]
	gift_card_legs = sorted(
		[leg for leg in planned_legs if leg["kind"] == "gift_card"],
		key=lambda leg: cstr(leg["gift_card"]),
	)

	for leg in gateway_legs:
		payment_entry_name = submit_refund_payment_entry(
			order_id,
			leg["capture"],
			leg["amount"] * leg["conversion"],
			gateway_requests=gateway_requests,
			cancelling=leg["cancelling"],
		)
		gateway_payment_entry = gateway_payment_entry or payment_entry_name
		payment_entries.append(payment_entry_name)

	for leg in gift_card_legs:
		gift_card_result = credit_gift_card_for_refund(
			order_id,
			leg["gift_card"],
			leg["amount"],
			submit_payment_entry=lambda leg=leg: submit_refund_payment_entry(
				order_id,
				leg["capture"],
				get_receipt_amount(leg),
				mode_of_payment=GIFT_CARD_PAYMENT_MODE,
			),
		)
		gift_card_refunds.append(gift_card_result)
		payment_entries.append(gift_card_result["payment_entry"])

	return {
		"payment_entry": payment_entries[0] if payment_entries else None,
		"payment_entries": payment_entries,
		"gateway_payment_entry": gateway_payment_entry,
		"gift_card_refunds": gift_card_refunds,
		"issued_gift_card": None,
		"credit_note": None,
		"disabled_purchased_cards": [],
		"total_refunded": flt(total_refunded, get_refund_precision(currency)),
	}


def get_refund_plan(
	order_id: str,
	amount: float | None = None,
	*,
	gateway_requests,
	cancelling: bool = False,
	expected_version: str | None = None,
) -> tuple | None:
	"""Legacy single-receipt wrapper kept for callers expecting `(payment_entry_doc, amount)`."""
	legs = get_multi_tender_refund_plan(
		order_id,
		amount,
		gateway_requests=gateway_requests,
		cancelling=cancelling,
		expected_version=expected_version,
	)
	if not legs:
		return None
	leg = legs[0]
	return leg["capture"], leg["amount"] * leg["conversion"]


def cancel_payment_entry(entry_name: str):
	frappe.get_doc("Payment Entry", entry_name, for_update=True).cancel()


@latest_committed_reads()
def cancel_failed_refund_entries(capture, gateway_requests):
	"""The gateway engine commits a payout's Pay entry before calling the gateway, so a failed payout
	leaves it submitted. Cancel it before a retry books the same money a second time."""
	requests = [
		row.name
		for row in gateway_requests
		if row.order_ref == capture.reference_no and row.gateway == capture.mode_of_payment
	]
	if not requests:
		return
	entries = frappe.db.get_values(
		"Payment Entry",
		# A payout re-recorded under another mode was paid outside the gateway; keep it.
		{
			"payment_type": "Pay",
			"docstatus": 1,
			"reference_no": capture.reference_no,
			"mode_of_payment": capture.mode_of_payment,
			"party_type": capture.party_type,
			"party": capture.party,
			"company": capture.company,
		},
		["name", "amended_from"],
		as_dict=True,
		for_update=True,
	)
	# Gateway Refund rows hold the original entry name, which an amendment does not carry.
	by_original = {get_refund_entry_original(entry, for_update=True): entry.name for entry in entries}
	statuses = {}
	if not by_original:
		return
	for row in read_gateway_refunds(requests, for_update=True):
		if row.payment_entry in by_original:
			statuses.setdefault(row.payment_entry, set()).add(row.status)
	for original in sorted(name for name, found in statuses.items() if found == {"Failed"}):
		cancel_payment_entry(by_original[original])


def submit_refund_payment_entry(
	order_id: str,
	payment_entry_doc,
	refund_amount: float,
	*,
	mode_of_payment: str | None = None,
	paid_from: str | None = None,
	gateway_requests=(),
	emit_telemetry: bool = True,
	cancelling: bool = False,
) -> str:
	resolved_mode = mode_of_payment or payment_entry_doc.mode_of_payment
	resolved_paid_from = paid_from or payment_entry_doc.paid_to
	with system_user_session():
		if gateway_requests:
			cancel_failed_refund_entries(payment_entry_doc, gateway_requests)
		new_payment_entry = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Pay",
				"mode_of_payment": resolved_mode,
				"party_type": payment_entry_doc.party_type,
				"party": payment_entry_doc.party,
				"company": payment_entry_doc.company,
				"paid_from": resolved_paid_from,
				"paid_to": payment_entry_doc.paid_from,
				"paid_amount": refund_amount,
				# validate_mandatory() runs before set_amounts(); equal currencies make both amounts identical.
				"received_amount": refund_amount,
				"reference_no": payment_entry_doc.reference_no,
				"reference_date": frappe.utils.nowdate(),
				"custom_remarks": 1,
				"remarks": f"{REFUND_ORDER_REMARK_PREFIX}{order_id}",
			}
		)
		new_payment_entry.flags.order_to_email = None if cancelling else order_id
		new_payment_entry.insert(ignore_permissions=True)
		new_payment_entry.submit()

	# Fired here too: cancel_order unlinks the capture first, so the Payment Entry hook can't find the order.
	order = frappe.db.get_value(
		"Sales Order", order_id, ["name", "currency", "conversion_rate"], as_dict=True
	)
	order.refunded_amount = new_payment_entry.received_amount
	fire_order_refunded(new_payment_entry, [order])
	if emit_telemetry:
		telemetry.capture("refund_issued")
	return new_payment_entry.name


def get_order_payments(
	order_id: str | int, *, for_update: bool = False, gateway_requests=None, order=None
) -> list:
	"""Submitted captures for one order, oldest first: those booked against its invoice or the order itself,
	and its gateway captures, which a cancelled invoice no longer references."""
	invoice_names = read_order_invoice_names(order_id, for_update=for_update)

	reference_filters = [{"reference_doctype": "Sales Order", "reference_name": order_id}]
	if invoice_names:
		reference_filters.append(
			{"reference_doctype": "Sales Invoice", "reference_name": ["in", invoice_names]}
		)

	payment_entry_names = set(read_order_gift_card_capture_entries(order_id, for_update=for_update))
	for filters in reference_filters:
		payment_entry_names.update(
			frappe.db.get_values(
				"Payment Entry Reference", filters, "parent", pluck=True, for_update=for_update
			)
		)
	return read_gateway_captures(
		order_id, payment_entry_names, for_update=for_update, gateway_requests=gateway_requests, order=order
	)


def read_gateway_captures(
	order_id, payment_entry_names, *, for_update=False, gateway_requests=None, order=None
):
	if gateway_requests is None:
		gateway_requests = read_order_gateway_requests(order_id, for_update=for_update)
	recorded = {row.capture_payment_entry: row for row in gateway_requests if row.capture_payment_entry}
	payments = read_capture_entries(payment_entry_names | recorded.keys(), for_update=for_update)
	submitted = {entry.name: entry for entry in payments if entry.docstatus == 1}
	for entry in payments:
		if entry.docstatus == 2 and (request := recorded.get(entry.name)):
			if replacement := read_capture_amendment(entry, request, for_update=for_update):
				submitted[replacement.name] = replacement

	matched = {(entry.reference_no, entry.mode_of_payment) for entry in submitted.values()}
	legacy_requests = [
		row
		for row in gateway_requests
		if row.order_ref and not row.capture_payment_entry and (row.order_ref, row.gateway) not in matched
	]
	if legacy_requests:
		order = order or frappe.db.get_value(
			"Sales Order", order_id, ["name", "customer", "company", "docstatus"], as_dict=True
		)
		if order and order.docstatus == 2:
			for entry in read_legacy_gateway_captures(order, legacy_requests, for_update=for_update):
				submitted[entry.name] = entry

	return sorted(submitted.values(), key=lambda entry: (entry.creation, entry.name))


CAPTURE_FIELDS = [
	"name",
	"creation",
	"docstatus",
	"paid_amount",
	"base_paid_amount",
	"paid_from_account_currency",
	"source_exchange_rate",
	"reference_no",
	"mode_of_payment",
	"party_type",
	"party",
	"company",
	"paid_from",
	"paid_to",
]


def read_capture_entries(names, *, for_update=False):
	if not names:
		return []
	return frappe.db.get_values(
		"Payment Entry",
		{"name": ["in", sorted(names)], "payment_type": "Receive", "docstatus": ["in", [1, 2]]},
		CAPTURE_FIELDS,
		as_dict=True,
		order_by="name",
		for_update=for_update,
	)


def read_capture_amendment(original, request, *, for_update=False):
	frontier = [original.name]
	submitted = []
	while frontier:
		children = frappe.db.get_values(
			"Payment Entry",
			{"amended_from": ["in", frontier], "docstatus": ["in", [1, 2]]},
			[*CAPTURE_FIELDS, "payment_type"],
			as_dict=True,
			for_update=for_update,
		)
		frontier = [child.name for child in children if child.docstatus == 2]
		submitted.extend(child for child in children if child.docstatus == 1)

	if len(submitted) != 1:
		return None
	replacement = submitted[0]
	receipt_rate = flt(original.source_exchange_rate) or 1
	request_rate = gateway_base_rate(
		request.currency_code,
		request.order_conversion_rate,
		original.paid_from_account_currency,
		receipt_rate,
	)
	request_remaining = convert_amount(
		flt(request.amount) - flt(request.refund_amount),
		request.currency_code or original.paid_from_account_currency,
		request_rate,
		original.paid_from_account_currency,
		receipt_rate,
	)
	required = min(flt(original.paid_amount), request_remaining)
	if (
		replacement.payment_type == "Receive"
		and refund_receipt_key(replacement) == refund_receipt_key(original)
		and replacement.reference_no == request.order_ref
		and replacement.mode_of_payment == request.gateway
		and (replacement.paid_from, replacement.paid_to) == (original.paid_from, original.paid_to)
		and flt(replacement.paid_amount) >= required
	):
		return replacement
	return None


def verified_refund_amount(payout, request):
	if not request.currency_code or not request.order_conversion_rate:
		return payout.paid_amount
	converted = payout.paid_amount * Coalesce(NullIf(payout.source_exchange_rate, 0), 1)
	return (
		Case()
		.when(
			NullIf(payout.paid_from_account_currency, "").notnull()
			& (payout.paid_from_account_currency != request.currency_code),
			Function(
				"ROUND",
				converted / request.order_conversion_rate,
				get_minor_unit_exponent(request.currency_code),
			),
		)
		.else_(payout.paid_amount)
	)


def read_legacy_gateway_captures(order, requests, *, for_update=False):
	entry = frappe.qb.DocType("Payment Entry")
	payout = frappe.qb.DocType("Payment Entry").as_("payout")
	refund = frappe.qb.DocType("Gateway Refund")
	reference = frappe.qb.DocType("Payment Entry Reference")
	references = frappe.qb.from_(reference).select(reference.name).where(reference.parent == entry.name)
	sessions = Criterion.any(
		(refund.payment_request == request.name)
		& (payout.reference_no == request.order_ref)
		& (payout.mode_of_payment == request.gateway)
		& (refund.amount == verified_refund_amount(payout, request))
		for request in requests
	)
	# Historical payouts store the Pay entry, whose reversal fields identify the original receipt.
	matches = (
		frappe.qb.from_(refund)
		.join(payout)
		.on(payout.name == refund.payment_entry)
		.join(entry)
		.on(
			(entry.reference_no == payout.reference_no)
			& (entry.mode_of_payment == payout.mode_of_payment)
			& (entry.party_type == payout.party_type)
			& (entry.party == payout.party)
			& (entry.company == payout.company)
			& (entry.paid_from == payout.paid_to)
			& (entry.paid_to == payout.paid_from)
		)
		.select(
			refund.payment_request,
			entry.name,
			entry.docstatus,
			Case().when(ExistsCriterion(references), 1).else_(0).as_("allocated"),
		)
		.where(
			sessions
			& (refund.status == "Failed")
			& (payout.payment_type == "Pay")
			& payout.docstatus.isin([1, 2])
			& (payout.remarks == f"{REFUND_ORDER_REMARK_PREFIX}{order.name}")
			& (refund.amount > 0)
			& (entry.creation < payout.creation)
			& (entry.party_type == "Customer")
			& (entry.party == order.customer)
			& (entry.company == order.company)
			& (entry.payment_type == "Receive")
			& entry.docstatus.isin([1, 2])
			& (entry.paid_amount >= payout.paid_amount)
		)
		.run(as_dict=True)
	)
	by_request = {}
	for match in matches:
		by_request.setdefault(match.payment_request, {})[match.name] = match
	names = set()
	for candidates in by_request.values():
		if len(candidates) == 1:
			[capture] = candidates.values()
			if capture.docstatus == 1 and not capture.allocated:
				names.add(capture.name)
	return [entry for entry in read_capture_entries(names, for_update=for_update) if entry.docstatus == 1]


def get_refund_refusal(
	order, reason: str, total_refunded: float = 0.0, *, fully_refunded=False, pending=False
) -> dict:
	"""Carries the same keys as a refundable order, so callers never branch on which shape they got."""
	return {
		"manual": False,
		"version": None,
		"can_refund": False,
		"fully_refunded": fully_refunded,
		"pending": pending,
		"reason": reason,
		"currency": order.currency,
		"only_charges": False,
		"amount_refunded": total_refunded,
		"refundable_amount": 0.0,
		"gateway_refundable": 0.0,
		"gift_cards": [],
		"is_mixed_order": False,
		"non_gift_card_refundable": 0.0,
		"purchased_gift_cards": [],
		"total_refundable": 0.0,
		"returned_refundable": 0.0,
		"remaining_captured": 0.0,
		"receipt": None,
		"receipt_conversion": None,
		"tenders": [],
		"reissue_tenders": [],
		"gift_cards_enabled": bool(is_gift_cards_enabled()),
	}


def read_matching_receipts(receipts, *, for_update=False):
	if not receipts:
		return {}
	entry = frappe.qb.DocType("Payment Entry")
	with_reference = [row for row in receipts if row.reference_no]
	without_reference = [row.name or row.entry_name for row in receipts if not row.reference_no]
	matches = refund_receipt_groups(entry, with_reference) if with_reference else None
	if without_reference:
		matches = (
			entry.name.isin(without_reference)
			if matches is None
			else matches | entry.name.isin(without_reference)
		)
	query = (
		frappe.qb.from_(entry)
		.select(
			entry.name,
			entry.reference_no,
			entry.party_type,
			entry.party,
			entry.company,
			entry.mode_of_payment,
			entry.source_exchange_rate,
			entry.paid_amount,
			entry.paid_from_account_currency,
			entry.base_paid_amount,
		)
		.where(entry.payment_type == "Receive")
		.where(entry.docstatus == 1)
		.where(matches)
		.orderby(entry.creation, entry.name)
	)
	if for_update:
		query = query.for_update()
	groups = {}
	for row in query.run(as_dict=True):
		groups.setdefault(refund_receipt_key(row), []).append(row)
	return groups


def lock_receipt_gateway_requests(order_id):
	groups = read_matching_receipts(get_order_payments(order_id))
	receipt_names = {row.name for group in groups.values() for row in group}
	order_names = read_receipt_orders(order_id, receipt_names)
	requests = {row.name: row for row in read_gateway_requests(sorted(order_names), for_update=True)}
	references = {key[0] for key in groups if key[0]}
	if references:
		requests.update(
			(row.name, row) for row in read_gateway_requests((), for_update=True, references=references)
		)
	return groups, order_names, list(requests.values())


def read_receipt_orders(order_id, receipt_names, *, for_update=False):
	order_names = {cstr(order_id)}
	if receipt_names:
		references = frappe.db.get_values(
			"Payment Entry Reference",
			{
				"parent": ["in", sorted(receipt_names)],
				"reference_doctype": ["in", ["Sales Order", "Sales Invoice"]],
			},
			["reference_doctype", "reference_name"],
			as_dict=True,
			for_update=for_update,
		)
		order_names.update(row.reference_name for row in references if row.reference_doctype == "Sales Order")
		invoices = {row.reference_name for row in references if row.reference_doctype == "Sales Invoice"}
		if invoices:
			order_names.update(
				frappe.db.get_values(
					"Sales Invoice Item",
					{"parent": ["in", sorted(invoices)]},
					"sales_order",
					pluck=True,
					for_update=for_update,
					wait=False,
				)
			)
	return order_names - {"", None}


def refund_payments(order, allocation, requests, *, for_update=False):
	payments = list(allocation.payments) if allocation else []
	allocated_ids = {row["id"] for row in payments}
	gift_card_capture_ids = read_order_gift_card_capture_entries(order.name, for_update=for_update)
	if not requests and not (gift_card_capture_ids - allocated_ids):
		return payments
	captures = read_gateway_captures(
		order.name,
		allocated_ids | gift_card_capture_ids,
		for_update=for_update,
		gateway_requests=requests,
		order=order,
	)
	recovered = {row.name: row for row in captures if row.name not in allocated_ids}
	if recovered:
		# A verified capture can replace a missing reference after cancellation or amendment.
		# Existing allocations remain authoritative, including allocations to other orders.
		allocated_elsewhere = frappe.db.get_values(
			"Payment Entry Reference",
			{"parent": ["in", sorted(recovered)]},
			"parent",
			pluck=True,
			for_update=for_update,
		)
		for name in allocated_elsewhere:
			recovered.pop(name, None)
		rate = flt(order.conversion_rate) or 1
		for row in recovered.values():
			base = flt(row.base_paid_amount)
			amount = flt(row.paid_amount) if row.paid_from_account_currency == order.currency else base / rate
			row.entry_name = row.name
			payments.append(
				{
					"id": row.name,
					"entry": row,
					"base_amount": base,
					"amount": amount,
					"at": cstr(row.creation),
				}
			)
		payments.sort(key=lambda row: (row["at"], row["id"]))
	return payments


def receipt_refund_limit(payment, captures, balance, order_currency, order_rate):
	"""Cap a reversal in the receipt currency, then express its limit in order currency."""
	mode = payment.mode_of_payment
	currency = payment.paid_from_account_currency
	rate = flt(payment.source_exchange_rate) or 1
	conversion = convert_amount(1, order_currency, order_rate, currency, rate)
	cash = sum(payment_amount_in(row, currency, rate) for row in captures)
	mode_cash = sum(payment_amount_in(row, currency, rate) for row in captures if row.mode_of_payment == mode)
	used = sum(payment_amount_in(row, currency, rate) for row in balance.payouts)
	mode_used = sum(
		payment_amount_in(row, currency, rate)
		for row in balance.payouts
		if (balance.gateway if row.name in balance.mirrored else row.mode_of_payment) == mode
	)
	gateway_used = convert_amount(
		balance.gateway_only + balance.reserved,
		balance.gateway_currency,
		balance.gateway_rate,
		currency,
		rate,
	)
	mode_remaining = mode_cash - mode_used
	if mode == balance.gateway and balance.gateway_limit is not None:
		gateway_remaining = convert_amount(
			balance.gateway_limit, balance.gateway_currency, balance.gateway_rate, currency, rate
		)
		mode_remaining = min(mode_remaining - gateway_used, gateway_remaining)
	return min(cash - used - gateway_used, mode_remaining) / conversion, conversion


def is_nothing_due(order_id: str) -> bool:
	"""A fully discounted order took no payment, so cancelling it refunds nothing."""
	order = frappe.get_doc("Sales Order", order_id)
	precision = get_refund_precision(order.currency)
	return flt(get_charge_amount(order), precision) == 0


def read_returned_value(order) -> float:
	returned_lines = frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": order.name, "docstatus": 1, "qty": ["<", 0]},
		pluck="so_detail",
	)
	if not returned_lines:
		return 0.0
	credited_lines = {*returned_lines, *(row.name for row in order.items if row.get("commera_is_gift_card"))}
	note_names = frappe.get_all(
		"Sales Invoice Item",
		filters={"sales_order": order.name, "docstatus": 1, "qty": ["<", 0]},
		pluck="parent",
		distinct=True,
	)
	if not note_names:
		return 0.0
	other_notes = {
		row.parent
		for row in frappe.get_all(
			"Sales Invoice Item", filters={"parent": ["in", note_names]}, fields=["parent", "so_detail"]
		)
		if row.so_detail not in credited_lines
	}
	notes = frappe.get_all(
		"Sales Invoice",
		filters={"name": ["in", sorted(set(note_names) - other_notes)], "is_return": 1},
		fields=["grand_total", "rounded_total", "disable_rounded_total"],
	)
	return sum(abs(get_rounded_or_grand_total(note)) for note in notes)


def get_refund_status(
	order_id: str | int, *, for_update=False, gateway_requests=None, permitted_payments=None
) -> dict:
	"""Refund math for one order. Callers must authorize access first."""
	order = frappe.get_doc("Sales Order", order_id, for_update=for_update)
	captures = None
	if gateway_requests is None:
		requests = read_order_gateway_requests(order_id, for_update=for_update)
	else:
		locked_groups, locked_orders, requests = gateway_requests
		discovered = [row for group in locked_groups.values() for row in group]
		# Two orders sharing a reference should lock the same receipt rows before allocating their own.
		captures = read_matching_receipts(discovered, for_update=for_update)
	allocation = read_orders_payments_batch([order_id], orders=[order], for_update=for_update).get(
		cstr(order_id)
	)
	order_requests = [row for row in requests if cstr(row.ref_docname) == cstr(order_id)]
	payments = refund_payments(order, allocation, order_requests, for_update=for_update)
	if not payments and order.custom_ecommerce_payment_mode == COD_PAYMENT_MODE:
		return get_refund_refusal(
			order, _("This order is paid on delivery, so it can be refunded once it has been delivered.")
		)
	if not payments:
		if any(row.capture_payment_entry for row in order_requests):
			return get_refund_refusal(
				order, _("The recorded gateway receipt has no verified submitted replacement.")
			)
		if order.docstatus == 2 and any(row.order_ref for row in order_requests):
			return get_refund_refusal(
				order, _("The gateway receipt for this cancelled order could not be verified.")
			)
		return get_refund_refusal(order, _("No payment has been captured for this order yet."))

	precision = get_refund_precision(order.currency)
	gift_cards_enabled = bool(is_gift_cards_enabled())
	payable_total = flt(get_charge_amount(order), precision)
	if captures is None:
		captures = read_matching_receipts([row["entry"] for row in payments])
		references = {key[0] for key in captures if key[0]}
		requests = read_gateway_requests((), references=references) if references else ()
	else:
		receipt_names = {row.name for group in captures.values() for row in group}
		locked_receipts = {row.name for row in discovered}
		order_names = read_receipt_orders(order_id, receipt_names, for_update=for_update)
		if (
			receipt_names - locked_receipts
			or order_names - locked_orders
			or any(row["id"] not in receipt_names for row in payments)
		):
			frappe.throw(_("Payments changed while preparing the refund. Please try again."))
	refund_entries = read_refund_entries(
		[row["entry"] for row in payments], for_update=for_update, permitted_payments=permitted_payments
	)
	gateway_refunds = read_refunds_by_request(requests, for_update=for_update)
	requests_by_ref = {row.order_ref: row for row in requests}
	gift_card_receipt_map = read_gift_card_receipt_map(payments)
	rate = flt(order.conversion_rate) or 1
	total_refunded = displayed_refunded = total_pending = 0.0
	pending = False
	gateway_tenders: list[dict] = []
	gift_card_tenders: list[dict] = []
	# Paid with a card that has since expired: refundable only as a new gift card.
	reissue_tenders: list[dict] = []
	gift_cards_summary: list[dict] = []

	for key, group in group_receipt_payments(payments).items():
		payouts = refund_entries.get(key, ())
		group_captures = captures.get(key) or [row["entry"] for row in group]
		balance = settle_receipt_group(
			group,
			payouts,
			requests_by_ref.get(key[0]),
			gateway_refunds,
			cstr(order_id),
			rate,
			order.currency,
			captures=group_captures,
		)
		group_refunded = balance.gateway_refunded_in_order + sum(amount for _, _, amount in balance.entries)
		total_refunded += group_refunded
		displayed_refunded += balance.gateway_refunded_in_order + sum(
			amount for entry, _, amount in balance.entries if entry.get("visible", True)
		)
		pending |= balance.order_reserved > 0
		order_pending = convert_amount(
			balance.order_reserved, balance.gateway_currency, balance.gateway_rate, order.currency, rate
		)
		total_pending += order_pending
		group_captured = sum(row["amount"] for row in group)
		group_remaining = group_captured - group_refunded - order_pending
		for row in group:
			payment = row["entry"]
			payment_entry_name = cstr(payment.entry_name)
			limit, conversion = receipt_refund_limit(payment, group_captures, balance, order.currency, rate)
			leg_limit = max(flt(min(limit, group_remaining), precision), 0.0)
			if (
				payment.mode_of_payment == GIFT_CARD_PAYMENT_MODE
				and payment_entry_name in gift_card_receipt_map
			):
				gift_card_meta = gift_card_receipt_map[payment_entry_name]
				is_disabled = gift_card_meta["status"] == "Disabled"
				is_expired = gift_card_meta["is_expired"]
				gift_card_refundable = 0.0 if is_disabled or is_expired else leg_limit
				gift_cards_summary.append(
					{
						"gift_card": gift_card_meta["gift_card"],
						"masked_code": gift_card_meta["masked_code"],
						"last_characters": gift_card_meta["last_characters"],
						"payment_entry": payment_entry_name,
						"captured": flt(group_captured, precision),
						"refunded": flt(group_refunded, precision),
						"refundable": gift_card_refundable,
						"is_expired": is_expired,
					}
				)
				tender = {
					"kind": "gift_card",
					"gift_card": gift_card_meta["gift_card"],
					"payment_entry": payment_entry_name,
					"refundable": leg_limit,
					"conversion": conversion,
				}
				if gift_card_refundable > 0:
					gift_card_tenders.append(tender)
				elif is_expired and not is_disabled and gift_cards_enabled and leg_limit > 0:
					reissue_tenders.append(tender)
				break
			if leg_limit > 0 and not gateway_tenders:
				gateway_tenders.append(
					{
						"kind": "gateway",
						"gift_card": None,
						"payment_entry": payment_entry_name,
						"refundable": leg_limit,
						"conversion": conversion,
					}
				)
				break

	total_refunded = flt(total_refunded, precision)
	displayed_refunded = flt(displayed_refunded, precision)
	remaining_captured = flt(sum(row["amount"] for row in payments) - total_refunded, precision)
	gateway_refundable = flt(sum(t["refundable"] for t in gateway_tenders), precision)
	gift_cards_refundable = flt(
		sum(t["refundable"] for t in [*gift_card_tenders, *reissue_tenders]), precision
	)
	combined_limit = flt(gateway_refundable + gift_cards_refundable, precision)
	total_refundable = flt(min(payable_total - total_refunded, remaining_captured, combined_limit), precision)
	refundable_amount = total_refundable

	if remaining_captured <= 0:
		refusal = get_refund_refusal(
			order,
			_("This order has already been refunded in full."),
			displayed_refunded,
			fully_refunded=True,
			pending=pending,
		)
		return {**refusal, "gift_cards": gift_cards_summary}
	if refundable_amount <= 0:
		refusal = get_refund_refusal(
			order, _("This order cannot be refunded."), displayed_refunded, pending=pending
		)
		return {**refusal, "remaining_captured": remaining_captured, "gift_cards": gift_cards_summary}

	purchased_context = get_order_purchased_gift_card_context(
		order.name, total_refundable, currency=order.currency
	)
	if reason := get_used_gift_cards_refusal(purchased_context):
		refusal = get_refund_refusal(order, reason, displayed_refunded, pending=pending)
		return {
			**refusal,
			"remaining_captured": remaining_captured,
			"gift_cards": gift_cards_summary,
			"purchased_gift_cards": purchased_context["purchased_gift_cards"],
		}

	# Prefer gateway receipt first for default allocation and backward-compatible `receipt` key.
	tenders = [*gateway_tenders, *gift_card_tenders]
	payout_tenders = [*tenders, *reissue_tenders]
	primary_tender = payout_tenders[0]
	receipt = primary_tender["payment_entry"]
	receipt_conversion = primary_tender["conversion"]

	payment_entries_by_name = {
		cstr(row.name): row
		for row in frappe.db.get_values(
			"Payment Entry",
			{"name": ("in", sorted({t["payment_entry"] for t in payout_tenders}))},
			[
				"name",
				"mode_of_payment",
				"reference_no",
				"paid_from_account_currency",
				"paid_to_account_currency",
			],
			as_dict=True,
			for_update=for_update,
		)
	}
	for tender in payout_tenders:
		capture_row = payment_entries_by_name[tender["payment_entry"]]
		if capture_row.paid_from_account_currency != capture_row.paid_to_account_currency:
			return get_refund_refusal(
				order,
				_("This payment crossed currencies; refund it from the accounts desk instead."),
				displayed_refunded,
				pending=pending,
			)

	primary_capture = payment_entries_by_name[receipt]
	gateway_request = (
		refund_gateway(payment_entries_by_name[gateway_tenders[0]["payment_entry"]], for_update=for_update)
		if gateway_tenders
		else None
	)
	is_manual = bool(gateway_tenders) and not bool(gateway_request)
	version = sha256_hash(
		frappe.as_json(
			[
				order.name,
				receipt,
				order.currency,
				refundable_amount,
				gateway_refundable,
				[(t["gift_card"], t["payment_entry"], t["refundable"]) for t in gift_card_tenders],
				[(t["gift_card"], t["payment_entry"], t["refundable"]) for t in reissue_tenders],
				receipt_conversion,
				total_refunded,
				pending,
				gateway_request,
				primary_capture.mode_of_payment,
				primary_capture.reference_no,
			]
		)
	)
	only_charges = total_refunded >= flt(order.net_total, precision)
	returned_unpaid = max(read_returned_value(order) - total_refunded - total_pending, 0.0)
	return {
		"version": version,
		"manual": is_manual,
		"can_refund": True,
		"fully_refunded": False,
		"pending": pending,
		"reason": None,
		"currency": order.currency,
		"only_charges": only_charges,
		"amount_refunded": displayed_refunded,
		"refundable_amount": refundable_amount,
		"gateway_refundable": gateway_refundable,
		"gift_cards": gift_cards_summary,
		"is_mixed_order": purchased_context["is_mixed_order"],
		"non_gift_card_refundable": purchased_context["non_gift_card_refundable"],
		"purchased_gift_cards": purchased_context["purchased_gift_cards"],
		"total_refundable": total_refundable,
		"returned_refundable": flt(min(returned_unpaid, total_refundable), precision),
		"remaining_captured": remaining_captured,
		"receipt": receipt,
		"receipt_conversion": receipt_conversion,
		"tenders": tenders,
		"reissue_tenders": reissue_tenders,
		"gift_cards_enabled": gift_cards_enabled,
	}
