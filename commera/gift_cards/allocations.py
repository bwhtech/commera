"""What a cart or order already has allocated to gift cards, read from the document."""

import frappe
from bwh_payments_core.currency import get_minor_unit_exponent
from frappe.utils.data import cint, flt

from commera.checkout.charges import get_charge_amount


def get_gift_card_allocations(doc) -> list[dict]:
	if not doc:
		return []
	raw = doc.get("commera_gift_card_allocations")
	if not raw:
		return []
	parsed = frappe.parse_json(raw) if isinstance(raw, str) else raw
	return [row for row in parsed if isinstance(row, dict)] if isinstance(parsed, list) else []


def get_gift_card_amount(doc) -> float:
	if not doc:
		return 0.0
	precision = get_doc_precision(doc)
	if stored := flt(doc.get("commera_gift_card_amount"), precision):
		return stored
	allocations = get_gift_card_allocations(doc)
	return flt(sum(flt(row.get("amount"), precision) for row in allocations), precision)


def get_amount_due(doc) -> float:
	if not doc:
		return 0.0
	precision = get_doc_precision(doc)
	return max(flt(get_charge_amount(doc) - get_gift_card_amount(doc), precision), 0.0)


def get_doc_precision(doc) -> int:
	currency = doc.get("currency") if doc else None
	doc_precision = 0
	if doc and hasattr(doc, "precision"):
		try:
			doc_precision = cint(doc.precision("grand_total"))
		except Exception:
			pass
	if not doc_precision:
		doc_precision = cint(frappe.get_precision("Quotation", "grand_total", currency))
	if currency:
		return max(doc_precision or 2, cint(get_minor_unit_exponent(currency)))
	return doc_precision or 2
