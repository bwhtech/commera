from functools import partial

import frappe
from frappe import _
from frappe.utils import escape_html, flt, formatdate

from commera.checkout.charges import get_charge_amount, get_charge_line_kind, get_shipping_rule_accounts
from commera.discounts.allocations import get_order_discount_rows
from commera.emails.notifications import (
	INVOICE_PRINT_FORMAT,
	get_brand_context,
	get_order_addresses,
	get_order_facts,
	get_order_items,
	get_order_totals,
)
from commera.gift_cards.accounting import is_tax_exempt_placeholder
from commera.localization.formatter import email_money
from commera.orders.digital import needs_shipping
from commera.orders.pickup import get_pickup_store, is_store_pickup
from commera.taxes.billing import get_billing_identity
from commera.taxes.regional import india
from commera.taxes.summary import get_tax_label

PACKING_SLIP_PRINT_FORMAT = "Commera Packing Slip"
ORDER_PRINT_FORMAT = "Commera Order Confirmation"
PRINT_TEMPLATES = "commera/templates/print"


def set_default_invoice_print_format():
	if frappe.db.get_single_value("Commera Settings", "print_format") in (None, "", "Standard"):
		frappe.db.set_single_value("Commera Settings", "print_format", INVOICE_PRINT_FORMAT)


def get_commera_print_view(doc) -> dict:
	if doc.doctype == "Sales Invoice":
		view = get_credit_note_view(doc) if doc.is_return else get_invoice_view(doc)
		template = "credit_note" if doc.is_return else "tax_invoice"
	elif doc.doctype == "Delivery Note":
		view, template = get_packing_slip_view(doc), "packing_slip"
	else:
		view, template = get_order_confirmation_view(doc), "order_confirmation"
	return {
		"template": f"{PRINT_TEMPLATES}/{template}.html",
		"tokens": get_print_tokens(),
		"brand": get_print_brand(doc.company, doc),
		"money": partial(format_print_money, currency=doc.currency),
		**view,
	}


def format_print_money(amount: float | None, currency: str) -> str:
	return escape_html(email_money(amount, currency=currency))


def get_print_tokens() -> dict:
	return frappe.get_file_json(frappe.get_app_path("commera", "templates", "print", "tokens.json"))


def get_print_brand(company: str, doc=None) -> dict:
	"""The seller's tax ID is the GSTIN the document was issued under, else the company's own."""
	brand = get_brand_context(company)
	country = frappe.get_cached_value("Company", company, "country") if company else None
	tax_id = (doc and doc.get("company_gstin")) or brand.get("tax_id")
	if not tax_id and company and frappe.get_meta("Company").has_field("gstin"):
		tax_id = frappe.get_cached_value("Company", company, "gstin")
	return {**brand, "tax_id": tax_id, "tax_id_label": "GSTIN" if country == "India" else _("Tax ID")}


def get_invoice_view(invoice) -> dict:
	from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
	from commera.gift_cards.presentation import get_order_payment_breakdown

	sales_order = get_source_order(invoice, "sales_order")
	has_tax_id = bool(get_print_brand(invoice.company, invoice)["tax_id"])
	outstanding = flt(invoice.outstanding_amount)
	breakdown = get_order_payment_breakdown(sales_order, invoice=invoice) if sales_order else None
	payment_method = sales_order.custom_ecommerce_payment_mode if sales_order else None
	if breakdown and breakdown["has_gift_cards"]:
		if not payment_method or payment_method == GIFT_CARD_PAYMENT_MODE:
			payment_method = _("Gift Card")
		else:
			payment_method = _("{0} + Gift Card").format(_(payment_method))
	return {
		"doc": {
			**get_invoice_document(invoice),
			"title": _("Tax invoice") if has_tax_id else _("Invoice"),
			"number_label": _("Tax invoice number") if has_tax_id else _("Invoice number"),
			"order_name": sales_order.name if sales_order else None,
			"transaction_date": formatdate(sales_order.transaction_date) if sales_order else None,
			"payment_method": payment_method,
			"payment_status": _("Paid in full")
			if outstanding <= 0
			else _("{0} due").format(email_money(outstanding, invoice.currency)),
			"payment_breakdown": breakdown,
		},
		"copy": {"closing": _("This invoice was issued electronically and is valid without a signature.")},
	}


def get_credit_note_view(credit_note) -> dict:
	sales_order = get_source_order(credit_note, "sales_order")
	return {
		"doc": {
			**get_invoice_document(credit_note),
			"title": _("Credit note"),
			"number_label": _("Credit note number"),
			"order_name": sales_order.name if sales_order else None,
			"return_against": credit_note.return_against,
			"return_against_date": formatdate(
				frappe.db.get_value("Sales Invoice", credit_note.return_against, "posting_date")
			)
			if credit_note.return_against
			else None,
			"refund_method": sales_order.custom_ecommerce_payment_mode if sales_order else None,
		},
		"copy": {
			"closing": _(
				"The credit is refunded to your original payment method. Questions? Write to us and we'll help."
			)
		},
	}


def get_invoice_document(invoice) -> dict:
	addresses = get_billed_addresses(invoice)
	taxes, charges = get_invoice_taxes(invoice)
	gst = india.get_invoice_gst_context(invoice)
	total_taxes = sum(tax["amount"] for tax in taxes)
	taxes_included = bool(taxes) and all(tax["included"] for tax in taxes)
	return {
		"name": invoice.name,
		"posting_date": formatdate(invoice.posting_date),
		"billing": addresses["billing"] or addresses["shipping"],
		"shipping": addresses["shipping"] if addresses["billing"] else None,
		"needs_shipping": needs_shipping(invoice),
		"customer_tax_id": get_billing_identity(invoice)["tax_id"],
		"hsn_breakup": gst["hsn_breakup"],
		"has_igst": gst["has_igst"],
		"has_cess": gst["has_cess"],
		"is_reverse_charge": gst["is_reverse_charge"],
		"lines": [
			{
				"item_name": row.item_name,
				"item_code": row.item_code,
				"gst_hsn_code": row.get("gst_hsn_code"),
				"qty": abs(flt(row.qty)),
				"rate": abs(flt(row.rate)),
				"amount": abs(flt(row.amount)),
			}
			for row in invoice.items
		],
		"subtotal": abs(flt(invoice.total)),
		"discounts": [
			{"label": row["label"], "amount": abs(row["amount"])} for row in get_order_discount_rows(invoice)
		],
		"charges": charges,
		"taxes": taxes,
		"total_taxes": total_taxes,
		"taxes_included": taxes_included,
		"taxable_value": get_invoice_taxable_value(invoice, taxes),
		"grand_total": abs(get_charge_amount(invoice)),
		"place_of_supply": invoice.get("place_of_supply"),
		"in_words": invoice.get("in_words"),
	}


def get_billed_addresses(doc) -> dict:
	"""Business details bill under the buyer's legal name."""
	addresses = get_order_addresses(doc)
	identity = get_billing_identity(doc)
	if identity["is_business"]:
		billed = "billing" if addresses["billing"] else "shipping"
		if addresses[billed]:
			if identity["name"]:
				addresses[billed] = {**addresses[billed], "name": identity["name"]}
		elif identity["name"] or identity["tax_id"]:
			addresses["billing"] = {"name": identity["name"] or doc.get("customer_name") or "", "lines": []}
	return addresses


def get_invoice_taxable_value(invoice, taxes: list[dict]) -> float:
	if not taxes:
		return abs(flt(invoice.net_total))
	rule = get_shipping_rule_accounts(invoice.shipping_rule)
	first_tax_row = next(
		(row.name for row in invoice.taxes if get_charge_line_kind(row, rule) == "tax"), None
	)
	buckets = get_rate_buckets(invoice).get(first_tax_row) if first_tax_row else None
	if buckets:
		return sum(abs(flt(bucket["taxable_value"])) for bucket in buckets.values())
	return taxes[0]["taxable_value"]


def get_invoice_taxes(invoice) -> tuple[list[dict], list[dict]]:
	"""A row taxing lines at several rates, as an Item Tax Template does, prints one line per rate."""
	rule = get_shipping_rule_accounts(invoice.shipping_rule)
	abbr = frappe.get_cached_value("Company", invoice.company, "abbr")
	rate_buckets = get_rate_buckets(invoice)
	taxes, charges = [], []
	for row in invoice.taxes:
		if is_tax_exempt_placeholder(row):
			continue
		label = get_tax_label(row.description, row.account_head, abbr)
		amount = abs(flt(row.tax_amount_after_discount_amount))
		if get_charge_line_kind(row, rule) != "tax":
			charges.append({"label": label, "amount": amount})
			continue
		buckets = rate_buckets.get(row.name) or {
			flt(row.rate): {"amount": amount, "taxable_value": flt(invoice.net_total)}
		}
		for rate, bucket in sorted(buckets.items()):
			taxes.append(
				{
					"label": label,
					"rate": f"{rate:g}%" if rate else None,
					"amount": abs(flt(bucket["amount"])) if len(buckets) > 1 else amount,
					"taxable_value": abs(flt(bucket["taxable_value"])),
					"included": bool(row.included_in_print_rate),
				}
			)
	if flt(invoice.rounding_adjustment) and not invoice.is_rounded_total_disabled():
		rounding = flt(invoice.rounding_adjustment)
		charges.append({"label": _("Rounding"), "amount": -rounding if invoice.is_return else rounding})
	return taxes, charges


def get_rate_buckets(invoice) -> dict[str, dict[float, dict]]:
	"""Per tax row, the taxable value and tax at each item rate, in the invoice currency."""
	conversion = flt(invoice.conversion_rate) or 1.0
	buckets: dict[str, dict[float, dict]] = {}
	for detail in invoice.get("item_wise_tax_details") or []:
		bucket = buckets.setdefault(detail.tax_row, {}).setdefault(
			flt(detail.rate), {"amount": 0.0, "taxable_value": 0.0}
		)
		bucket["amount"] += flt(detail.amount) / conversion
		bucket["taxable_value"] += flt(detail.taxable_amount) / conversion
	return buckets


def get_packing_slip_view(delivery_note) -> dict:
	sales_order = get_source_order(delivery_note, "against_sales_order")
	addresses = get_order_addresses(delivery_note)
	is_pickup = bool(sales_order) and is_store_pickup(sales_order)
	shipping = (
		addresses["shipping"] or addresses["billing"] or {"name": delivery_note.customer_name, "lines": []}
	)
	item_codes = [row.item_code for row in delivery_note.items]
	return {
		"doc": {
			"name": delivery_note.name,
			"packed_on": formatdate(delivery_note.posting_date),
			"order_name": sales_order.name if sales_order else delivery_note.name,
			"shipping": {**shipping, "lines": []} if is_pickup else shipping,
			"is_store_pickup": is_pickup,
			"contact_mobile": delivery_note.contact_mobile,
			"delivery_method": get_delivery_method(sales_order),
			"lines": [
				{**item, "item_code": item_code}
				for item, item_code in zip(get_order_items(delivery_note), item_codes, strict=True)
			],
			"total_qty": f"{flt(delivery_note.total_qty):g}",
		},
		"copy": {
			"closing": _("Something missing or wrong in this parcel? Write to us and quote the order number.")
		},
	}


def get_order_confirmation_view(sales_order) -> dict:
	items = get_order_items(sales_order)
	total = get_charge_amount(sales_order)
	return {
		"doc": {
			"name": sales_order.name,
			"transaction_date": formatdate(sales_order.transaction_date),
			"contact_email": sales_order.contact_email,
			"contact_mobile": sales_order.contact_mobile,
			"customer_tax_id": get_billing_identity(sales_order)["tax_id"],
			**get_billed_addresses(sales_order),
			"pickup_store": get_pickup_store(sales_order),
			"facts": get_order_facts(sales_order, total),
			"lines": [
				{**item, **get_unit_prices(row)} for item, row in zip(items, sales_order.items, strict=True)
			],
			"totals": get_order_totals(sales_order, items, total),
		},
		"copy": {
			"heading": _("Thanks, {0}. Your order is in.").format(
				(sales_order.customer_name or "").split(" ")[0]
			),
			"intro": _("We've received your order and our team is getting it ready.")
			if needs_shipping(sales_order)
			else _("We've received your order. Your digital gift card details are delivered by email."),
			"closing": _("Need to change something? Write to us and quote the order number."),
		},
	}


def get_unit_prices(row) -> dict:
	rate = flt(row.rate) + flt(row.get("custom_code_discount"))
	was_rate = flt(row.price_list_rate)
	return {"item_code": row.item_code, "rate": rate, "was_rate": was_rate if was_rate > rate else None}


def get_source_order(doc, fieldname: str):
	order_name = next((row.get(fieldname) for row in doc.items if row.get(fieldname)), None)
	return frappe.get_doc("Sales Order", order_name) if order_name else None


def get_delivery_method(sales_order) -> str | None:
	if not sales_order:
		return None
	return (
		_("Store pickup")
		if sales_order.get("custom_is_store_pickup")
		else sales_order.get("custom_delivery_option")
	)
