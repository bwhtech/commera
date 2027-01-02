"""Releases open wholesale checkouts on revocation and rechecks wholesale state before paid settlement."""

import frappe
from frappe import _
from frappe.utils.data import cint

from commera.b2b.settings import is_b2b_enabled, is_b2b_quotes_enabled
from commera.checkout.approval import (
	REVIEWED_CHECKOUT_FIELD,
	REVIEWED_TOTAL_FIELD,
	get_cod_total_key,
)


def get_wholesale_settlement_refusal(quotation) -> tuple[str, str] | None:
	"""Return (reason_code, reason) when a wholesale quote or cart can no longer become an order."""
	is_quote = cint(quotation.get("commera_is_b2b_quote"))
	if not is_quote and not cint(quotation.get("commera_is_wholesale")):
		return None

	if is_quote and not is_b2b_quotes_enabled():
		return (
			"wholesale_revoked",
			_("Wholesale quotes are no longer enabled; reconcile or refund the payment."),
		)
	if not is_quote and not is_b2b_enabled():
		return (
			"wholesale_revoked",
			_("Wholesale ordering is no longer enabled; reconcile or refund the payment."),
		)

	customer_name = quotation.party_name if quotation.quotation_to == "Customer" else None
	customer = (
		frappe.db.get_value("Customer", customer_name, ["disabled", "commera_b2b_status"], as_dict=True)
		if customer_name
		else None
	)
	if not customer or cint(customer.disabled) or customer.commera_b2b_status != "Approved":
		return (
			"wholesale_revoked",
			_("Wholesale approval for {0} is no longer active; reconcile or refund the payment.").format(
				customer_name or quotation.name
			),
		)

	if is_quote:
		from commera.b2b.quotes import effective_quote_status

		status = effective_quote_status(quotation)
		if status != "Quoted":
			return (
				"quote_not_payable",
				_("Quote {0} is {1} and can no longer be accepted; reconcile or refund the payment.").format(
					quotation.name, status
				),
			)
	return None


def on_customer_update(doc, method=None):
	before = doc.get_doc_before_save()
	if not before or before.get("commera_b2b_status") != "Approved" or cint(before.get("disabled")):
		return
	if doc.get("commera_b2b_status") != "Approved" or cint(doc.get("disabled")):
		release_wholesale_checkouts(customer=doc.name)


def on_settings_update(doc, method=None):
	before = doc.get_doc_before_save()
	if not before:
		return
	if cint(before.get("b2b_enabled")) and not cint(doc.get("b2b_enabled")):
		release_wholesale_checkouts()
	elif cint(before.get("b2b_allow_quotes")) and not cint(doc.get("b2b_allow_quotes")):
		release_wholesale_checkouts(quotes_only=True)


def release_wholesale_checkouts(*, customer: str | None = None, quotes_only: bool = False):
	quotations = get_open_wholesale_quotations(customer=customer, quotes_only=quotes_only)
	if not quotations:
		return
	clear_wholesale_cod_approvals(quotations)

	pending_requests = frappe.get_all(
		"Gateway Payment Request",
		filters={
			"ref_doctype": "Quotation",
			"ref_docname": ("in", quotations),
			"status": "Pending",
		},
		pluck="name",
		order_by="name",
	)
	for request_name in pending_requests:
		release_wholesale_payment_request(request_name)


def clear_wholesale_cod_approvals(quotations: list[str]):
	for quotation_name in quotations:
		frappe.cache.delete_value(get_cod_total_key(quotation_name))
	quotation = frappe.qb.DocType("Quotation")
	(
		frappe.qb.update(quotation)
		.set(quotation[REVIEWED_CHECKOUT_FIELD], None)
		.set(quotation[REVIEWED_TOTAL_FIELD], 0)
		.where(quotation.name.isin(quotations) & quotation[REVIEWED_CHECKOUT_FIELD].isnotnull())
	).run()


def release_wholesale_payment_request(request_name: str):
	try:
		frappe.get_doc("Gateway Payment Request", request_name).release_if_unpaid()
	except Exception:
		frappe.log_error(
			title="Could not release wholesale payment request",
			reference_doctype="Gateway Payment Request",
			reference_name=request_name,
		)


def get_open_wholesale_quotations(*, customer: str | None = None, quotes_only: bool = False) -> list[str]:
	quotation = frappe.qb.DocType("Quotation")
	scope = (
		(quotation.commera_is_b2b_quote == 1)
		if quotes_only
		else ((quotation.commera_is_b2b_quote == 1) | (quotation.commera_is_wholesale == 1))
	)
	query = (
		frappe.qb.from_(quotation)
		.select(quotation.name)
		.where(
			scope
			& (quotation.docstatus < 2)
			& (quotation.commera_b2b_sales_order.isnull() | (quotation.commera_b2b_sales_order == ""))
		)
	)
	if customer:
		query = query.where((quotation.quotation_to == "Customer") & (quotation.party_name == customer))
	return query.run(pluck=True)
