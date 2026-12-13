import frappe
from frappe import _
from frappe.utils.data import cint, cstr, flt, getdate, nowdate

from commera.api.signup import create_shopper_user, validate_single_email
from commera.b2b.accounts import get_customer_credit_summary
from commera.b2b.quotes import (
	convert_quote_to_sales_order,
	effective_quote_status,
	format_quote_detail,
)
from commera.b2b.settings import B2B_STATUSES
from commera.core import add_portal_user_after_linking_contacts, get_long_contact_name, get_user_by_email
from commera.storefront_cache import bump_epochs
from commera.utils import get_store_company, get_store_currency

PAGE_LENGTH = 20
MAX_PAGE_LENGTH = 100
QUOTE_TABS = ("all", "requested", "quoted", "accepted", "closed")


QUOTE_PRIORITY = {"requested": 0, "quoted": 1, "accepted": 2, "closed": 3}


@frappe.whitelist()
@frappe.read_only()
def get_quotes(
	status: str | None = None,
	tab: str | None = None,
	search: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
):
	"""B2B Quote Requests list for the merchant dashboard."""
	frappe.has_permission("Quotation", ptype="read", throw=True)
	active_tab = (cstr(status or tab).strip().lower()) or "all"
	if active_tab not in QUOTE_TABS:
		frappe.throw(_("Unknown quote tab {0}.").format(active_tab))

	base_filters = [["custom_is_b2b_quote", "=", 1]]
	search_term = cstr(search).strip()
	or_filters = None
	if search_term:
		or_filters = [
			["name", "like", f"%{search_term}%"],
			["customer_name", "like", f"%{search_term}%"],
			["custom_b2b_po_no", "like", f"%{search_term}%"],
		]
		if search_term.upper().startswith("Q-"):
			or_filters.append(["name", "like", f"%CART-{search_term[2:]}%"])

	all_rows = frappe.get_all(
		"Quotation",
		filters=base_filters,
		or_filters=or_filters,
		fields=[
			"name",
			"party_name",
			"customer_name",
			"contact_email",
			"transaction_date",
			"valid_till",
			"grand_total",
			"currency",
			"total_qty",
			"docstatus",
			"custom_b2b_quote_status",
			"custom_b2b_po_no",
			"custom_b2b_needed_by",
			"custom_b2b_sales_order",
			"payment_terms_template",
			"creation",
		],
		order_by="creation desc",
	)

	tab_counts = {"requested": 0, "quoted": 0, "accepted": 0, "closed": 0}
	filtered = []
	for row in all_rows:
		eff = effective_quote_status(row)
		bucket = _status_bucket(eff)
		tab_counts[bucket] += 1
		if active_tab == "all" or bucket == active_tab:
			filtered.append((row, eff, bucket))

	if active_tab == "all":
		filtered.sort(key=lambda entry: QUOTE_PRIORITY.get(entry[2], 9))

	offset = max(cint(start), 0)
	limit = min(cint(page_length) or PAGE_LENGTH, MAX_PAGE_LENGTH)
	page_rows = filtered[offset : offset + limit]

	return {
		"quotes": [
			{
				"name": row.name,
				"customer": row.party_name,
				"customer_name": row.customer_name or row.party_name,
				"contact_email": row.contact_email,
				"status": eff,
				"date": cstr(row.transaction_date),
				"valid_till": cstr(row.valid_till) if row.valid_till else None,
				"needed_by": cstr(row.custom_b2b_needed_by) if row.custom_b2b_needed_by else None,
				"total": flt(row.grand_total),
				"currency": row.currency,
				"item_count": flt(row.total_qty),
				"po_no": row.custom_b2b_po_no or None,
				"sales_order": row.custom_b2b_sales_order or None,
				"payment_terms": row.payment_terms_template or None,
			}
			for row, eff, _bucket in page_rows
		],
		"total": len(filtered),
		"tab_counts": tab_counts,
	}


def _status_bucket(status: str) -> str:
	if status == "Requested":
		return "requested"
	if status == "Quoted":
		return "quoted"
	if status == "Accepted":
		return "accepted"
	return "closed"


@frappe.whitelist()
@frappe.read_only()
def get_quote(quote: str):
	"""Full detail of one B2B Quote Request for merchant pricing and approval."""
	frappe.has_permission("Quotation", doc=quote, ptype="read", throw=True)
	doc = frappe.get_doc("Quotation", quote)
	if not cint(doc.get("custom_is_b2b_quote")):
		frappe.throw(_("Quotation {0} is not a B2B quote request.").format(quote))

	detail = format_quote_detail(doc)
	detail["shipping_address"] = doc.shipping_address or doc.address_display or ""
	detail["can_edit"] = cint(doc.docstatus) == 0 and detail["status"] == "Requested"
	detail["can_send"] = cint(doc.docstatus) == 0 and detail["status"] == "Requested"
	detail["can_convert"] = cint(doc.docstatus) == 1 and detail["status"] == "Quoted" and not detail["sales_order"]
	detail["payment_terms_options"] = frappe.get_all(
		"Payment Terms Template", pluck="name", order_by="name asc", limit=100
	)
	detail["credit"] = get_customer_credit_summary(doc.party_name, doc.company)
	return detail


@frappe.whitelist(methods=["POST"])
def save_quote_pricing(
	quote: str,
	items: list | str | None = None,
	valid_till: str | None = None,
	payment_terms: str | None = None,
	merchant_note: str | None = None,
):
	"""Update line rates/quantities and terms on a draft B2B Quote Request."""
	frappe.has_permission("Quotation", doc=quote, ptype="write", throw=True)
	doc = frappe.get_doc("Quotation", quote)
	if not cint(doc.get("custom_is_b2b_quote")) or cint(doc.docstatus) != 0:
		frappe.throw(_("Only a requested draft quote can be edited."))

	_apply_quote_updates(doc, items=items, valid_till=valid_till, payment_terms=payment_terms, merchant_note=merchant_note)
	doc.save()
	return get_quote(doc.name)


@frappe.whitelist(methods=["POST"])
def send_quote(
	quote: str,
	items: list | str | None = None,
	valid_till: str | None = None,
	payment_terms: str | None = None,
	merchant_note: str | None = None,
):
	"""Finalize and submit the ERPNext Quotation so the buyer can review and accept it."""
	frappe.has_permission("Quotation", doc=quote, ptype="submit", throw=True)
	doc = frappe.get_doc("Quotation", quote)
	if not cint(doc.get("custom_is_b2b_quote")) or cint(doc.docstatus) != 0:
		frappe.throw(_("Only a requested draft quote can be sent."))

	_apply_quote_updates(doc, items=items, valid_till=valid_till, payment_terms=payment_terms, merchant_note=merchant_note)
	if not doc.valid_till or getdate(doc.valid_till) < getdate(nowdate()):
		doc.valid_till = frappe.utils.add_days(nowdate(), 14)
	doc.custom_b2b_quote_status = "Quoted"
	doc.save()
	doc.submit()
	return get_quote(doc.name)


def _apply_quote_updates(doc, *, items=None, valid_till=None, payment_terms=None, merchant_note=None):
	if items is not None:
		parsed = frappe.parse_json(items) if isinstance(items, str) else items
		updates = {cstr(row.get("name")): row for row in (parsed or []) if row.get("name")}
		for row in doc.items:
			if row.name not in updates:
				continue
			patch = updates[row.name]
			if "qty" in patch:
				qty = flt(patch["qty"])
				if qty <= 0:
					frappe.throw(_("Quantity must be greater than 0."))
				row.qty = qty
			if "rate" in patch:
				rate = flt(patch["rate"])
				if rate < 0:
					frappe.throw(_("Unit rate cannot be negative."))
				base_rate = flt(row.price_list_rate)
				if base_rate > rate:
					row.discount_percentage = 0
					row.discount_amount = flt(base_rate - rate, 6)
				else:
					row.price_list_rate = rate
					row.discount_percentage = 0
					row.discount_amount = 0
				row.rate = rate
				row.ignore_pricing_rule = 1
	if valid_till is not None:
		doc.valid_till = getdate(valid_till) if cstr(valid_till).strip() else None
	if payment_terms is not None:
		doc.payment_terms_template = cstr(payment_terms).strip() or None
		doc.payment_schedule = []
	if merchant_note is not None:
		doc.custom_b2b_merchant_note = cstr(merchant_note).strip() or None
	doc.calculate_taxes_and_totals()


@frappe.whitelist(methods=["POST"])
def convert_quote_to_order(quote: str):
	"""Merchant converts a sent quote directly into an ERPNext Sales Order."""
	frappe.has_permission("Quotation", doc=quote, ptype="read", throw=True)
	frappe.has_permission("Sales Order", ptype="create", throw=True)
	doc = frappe.get_doc("Quotation", quote)
	if not cint(doc.get("custom_is_b2b_quote")):
		frappe.throw(_("Quotation {0} is not a B2B quote request.").format(quote))
	result = convert_quote_to_sales_order(doc, shopper=doc.owner)
	return {"sales_order": result["sales_order"], "quote": get_quote(doc.name)}


@frappe.whitelist(methods=["POST"])
def decline_quote(quote: str, reason: str | None = None):
	"""Mark a B2B quote request as Declined."""
	frappe.has_permission("Quotation", doc=quote, ptype="write", throw=True)
	doc = frappe.get_doc("Quotation", quote)
	if not cint(doc.get("custom_is_b2b_quote")):
		frappe.throw(_("Quotation {0} is not a B2B quote request.").format(quote))
	if doc.get("custom_b2b_sales_order"):
		frappe.throw(_("This quote has already been converted to an order."))

	doc.db_set("custom_b2b_quote_status", "Declined")
	if reason := cstr(reason).strip():
		doc.add_comment("Comment", _("Merchant declined quote: {0}").format(reason))
	return get_quote(doc.name)


@frappe.whitelist()
@frappe.read_only()
def get_customer_b2b(customer: str):
	"""B2B configuration, credit limit, buyers, and quote count for one Customer."""
	frappe.has_permission("Customer", doc=customer, ptype="read", throw=True)
	doc = frappe.get_doc("Customer", customer)
	company = get_store_company()
	currency = get_store_currency()

	price_lists = frappe.get_all(
		"Price List",
		filters={"selling": 1, "enabled": 1, "currency": currency},
		pluck="name",
		order_by="name asc",
		limit=100,
	)
	payment_terms = frappe.get_all(
		"Payment Terms Template", pluck="name", order_by="name asc", limit=100
	)
	portal_users = [row.user for row in doc.get("portal_users") or [] if row.user]
	buyers = []
	if portal_users:
		buyers = frappe.get_all(
			"User",
			filters={"name": ("in", portal_users)},
			fields=["name", "email", "full_name", "enabled"],
		)
	quotes_count = frappe.db.count("Quotation", {"party_name": doc.name, "custom_is_b2b_quote": 1})

	return {
		"customer": doc.name,
		"customer_type": doc.customer_type or "Individual",
		"tax_id": cstr(doc.tax_id),
		"b2b_status": cstr(doc.get("custom_b2b_status")),
		"allow_net_terms": bool(cint(doc.get("custom_b2b_allow_net_terms"))),
		"default_price_list": cstr(doc.default_price_list),
		"payment_terms": cstr(doc.payment_terms),
		"b2b_notes": cstr(doc.get("custom_b2b_notes")),
		"currency": currency,
		"credit": get_customer_credit_summary(doc.name, company),
		"buyers": buyers,
		"quotes_count": quotes_count,
		"price_lists": price_lists,
		"payment_terms_options": payment_terms,
	}


@frappe.whitelist(methods=["POST"])
def save_customer_b2b(
	customer: str,
	customer_type: str | None = None,
	tax_id: str | None = None,
	b2b_status: str | None = None,
	allow_net_terms: int | bool | None = None,
	default_price_list: str | None = None,
	payment_terms: str | None = None,
	credit_limit: float | str | None = None,
):
	"""Save B2B wholesale settings and optional ERPNext credit limit for a Customer."""
	frappe.has_permission("Customer", doc=customer, ptype="write", throw=True)
	doc = frappe.get_doc("Customer", customer)

	if customer_type is not None:
		if customer_type not in ("Company", "Individual", "Partnership"):
			frappe.throw(_("Invalid customer type."))
		doc.customer_type = customer_type
	if tax_id is not None:
		doc.tax_id = cstr(tax_id).strip() or None
	if b2b_status is not None:
		status_val = cstr(b2b_status).strip()
		if status_val and status_val not in B2B_STATUSES:
			frappe.throw(_("Invalid B2B status {0}.").format(status_val))
		doc.custom_b2b_status = status_val or None
		if status_val == "Approved" and doc.customer_type == "Individual":
			doc.customer_type = "Company"
	if allow_net_terms is not None:
		doc.custom_b2b_allow_net_terms = cint(allow_net_terms)
	if default_price_list is not None:
		doc.default_price_list = cstr(default_price_list).strip() or None
	if payment_terms is not None:
		doc.payment_terms = cstr(payment_terms).strip() or None
	if credit_limit is not None and cstr(credit_limit).strip() != "":
		_set_customer_credit_limit(doc, flt(credit_limit))

	doc.save()
	bump_epochs("party", "prices")
	return get_customer_b2b(doc.name)


def _set_customer_credit_limit(doc, amount: float):
	company = get_store_company()
	if not company:
		return
	if amount < 0:
		frappe.throw(_("Credit limit cannot be negative."))
	row = next((r for r in doc.get("credit_limits") or [] if r.company == company), None)
	if amount == 0:
		if row:
			doc.credit_limits = [r for r in doc.credit_limits if r.company != company]
		return
	if row:
		row.credit_limit = amount
	else:
		doc.append("credit_limits", {"company": company, "credit_limit": amount})


@frappe.whitelist(methods=["POST"])
def approve_b2b_customer(customer: str):
	return save_customer_b2b(customer, b2b_status="Approved", customer_type="Company")


@frappe.whitelist(methods=["POST"])
def reject_b2b_customer(customer: str):
	return save_customer_b2b(customer, b2b_status="Rejected", allow_net_terms=0)


@frappe.whitelist(methods=["POST"])
def add_company_buyer(customer: str, email: str, first_name: str | None = None):
	"""Link an additional buyer login to a B2B Company Customer."""
	frappe.has_permission("Customer", doc=customer, ptype="write", throw=True)
	clean_email = cstr(email).strip().lower()
	validate_single_email(clean_email)
	doc = frappe.get_doc("Customer", customer)

	user_name = get_user_by_email(clean_email)
	if not user_name:
		name = cstr(first_name).strip() or clean_email.split("@", 1)[0]
		user_name = create_shopper_user(clean_email, name)

	if not frappe.db.exists("Portal User", {"parent": doc.name, "user": user_name}):
		add_portal_user_after_linking_contacts(doc, user_name)

	if not frappe.db.exists("Contact Email", {"email_id": clean_email, "parenttype": "Contact"}):
		contact = frappe.new_doc("Contact")
		contact.update(
			{
				"first_name": cstr(first_name).strip() or clean_email.split("@", 1)[0],
				"user": user_name,
				"email_ids": [{"email_id": clean_email, "is_primary": 1}],
			}
		)
		contact.append("links", {"link_doctype": "Customer", "link_name": doc.name})
		contact.flags.ignore_mandatory = True
		contact.insert(ignore_permissions=True, set_name=get_long_contact_name(contact))

	bump_epochs("party")
	return get_customer_b2b(doc.name)


@frappe.whitelist(methods=["POST"])
def remove_company_buyer(customer: str, user: str):
	"""Unlink a portal buyer login from a B2B Company Customer."""
	frappe.has_permission("Customer", doc=customer, ptype="write", throw=True)
	target = cstr(user).strip()
	doc = frappe.get_doc("Customer", customer)
	doc.portal_users = [row for row in (doc.get("portal_users") or []) if row.user != target]
	doc.save()
	bump_epochs("party")
	return get_customer_b2b(doc.name)
