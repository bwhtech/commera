import frappe
from bwh_payments_core.currency import to_minor_units
from bwh_payments_core.engine.payment_request import CLOSED_STATUSES
from frappe import _
from frappe.utils.data import cint, flt, fmt_money

from commera import telemetry
from commera.b2b.quotes import place_quote_paid_order
from commera.checkout.payments import place_order
from commera.commera_payment_gateways.connectors import PROFILE_DOCTYPE
from commera.commera_payment_gateways.late_payments import notify_late_gift_card_shortfall
from commera.core import latest_committed_reads
from commera.gift_cards.holds import prepare_split_tender_capture, release_holds_for_payment_request
from commera.gift_cards.redemption import get_amount_due, get_gift_card_amount
from commera.notifications import send_payment_failed_email


def on_payment_request_update(doc, method=None):
	"""Turn a paid gateway request into a Sales Order, exactly once per payment."""
	try:
		send_payment_failed_email(doc)
	except Exception:
		frappe.log_error(
			title="Could not send the payment_failed email",
			reference_doctype=doc.doctype,
			reference_name=doc.name,
		)
	capture_payment_failure(doc)

	if doc.status in CLOSED_STATUSES:
		release_holds_for_payment_request(doc.name)
		return

	if doc.status != "Paid" or doc.ref_doctype != "Quotation":
		return

	# Locked under for_update so a replayed webhook and a confirm_payment poll never place twice.
	with latest_committed_reads():
		row = frappe.db.get_value(
			"Quotation",
			doc.ref_docname,
			["docstatus", "commera_is_b2b_quote", "commera_b2b_sales_order"],
			as_dict=True,
			for_update=True,
		)
	if not row:
		return
	if cint(row.commera_is_b2b_quote):
		if row.commera_b2b_sales_order or cint(row.docstatus) != 1:
			return
		quotation = frappe.get_doc("Quotation", doc.ref_docname)
		validate_charged_amount_matches_cart(quotation, doc)
		sales_order = place_quote_paid_order(
			quotation,
			payment_mode=doc.gateway,
			gateway_amount=flt(doc.amount),
			gateway_reference=doc.order_ref,
			gateway_request=doc,
		)
	else:
		if cint(row.docstatus) != 0:
			return
		quotation = frappe.get_doc("Quotation", doc.ref_docname)
		validate_charged_amount_matches_cart(quotation, doc)
		gift_card_allocations = None
		active_holds_by_card = None
		if get_gift_card_amount(quotation) > 0:
			capture_plan = prepare_split_tender_capture(quotation, doc.name)
			if capture_plan["shortfall"]:
				release_holds_for_payment_request(doc.name)
				doc.db_set(
					{
						"status_reason_code": "gift_card_shortfall",
						"status_reason": capture_plan["shortfall"],
					},
					update_modified=False,
				)
				frappe.log_error(
					title=_("Split-tender gift card shortfall on {0}").format(doc.name),
					message=capture_plan["shortfall"],
					reference_doctype="Quotation",
					reference_name=quotation.name,
					defer_insert=True,
				)
				notify_late_gift_card_shortfall(quotation, doc, capture_plan["shortfall"])
				return
			gift_card_allocations = capture_plan["allocations"]
			active_holds_by_card = capture_plan["holds_by_card"]
		sales_order = place_order(
			quotation,
			payment_mode=doc.gateway,
			gateway_amount=flt(doc.amount),
			gateway_reference=doc.order_ref,
			gateway_request=doc,
			gift_card_allocations=gift_card_allocations,
			active_holds_by_card=active_holds_by_card,
		)

	# Repointed with db_set rather than save() so this hook does not re-enter on its own write.
	doc.db_set({"ref_doctype": "Sales Order", "ref_docname": sales_order.name}, update_modified=False)


def capture_payment_failure(payment_request):
	if payment_request.status != "Not Paid" or payment_request.ref_doctype != "Quotation":
		return
	before_save = payment_request.get_doc_before_save()
	if before_save and before_save.status == "Not Paid":
		return
	gateway_settings = frappe.get_cached_value(PROFILE_DOCTYPE, payment_request.gateway, "gateway_settings")
	telemetry.capture("checkout_payment_failed", {"provider": telemetry.get_provider(gateway_settings)})


def validate_charged_amount_matches_cart(quotation, payment_request):
	"""Refuse a cart that no longer costs what the gateway charged - ref_docname is a live editable draft."""
	currency = payment_request.currency_code
	validate_charged_currency_matches_cart(quotation, currency)
	cart_amount = get_amount_due(quotation)
	charged_amount = flt(payment_request.amount)
	# Minor units, because two float totals that render identically are routinely not `==`.
	if to_minor_units(cart_amount, currency) == to_minor_units(charged_amount, currency):
		return

	frappe.throw(
		_(
			"Order {0} now totals {1} but only {2} was collected. The order has not been placed;"
			" reconcile or refund the payment before releasing any goods."
		).format(
			quotation.name,
			fmt_money(cart_amount, currency=currency),
			fmt_money(charged_amount, currency=currency),
		),
		title=_("Paid Amount Does Not Match The Order"),
	)


def validate_charged_currency_matches_cart(quotation, currency: str):
	"""The same number in another currency is another amount."""
	if currency == quotation.currency:
		return

	frappe.throw(
		_(
			"Order {0} is priced in {1} but the payment was collected in {2}. The order has not been placed;"
			" reconcile or refund the payment before releasing any goods."
		).format(quotation.name, quotation.currency, currency),
		title=_("Paid Currency Does Not Match The Order"),
	)
