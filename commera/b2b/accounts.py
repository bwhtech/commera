import frappe
from frappe import _
from frappe.utils.data import cint, cstr, flt, fmt_money

from commera.api.signup import create_shopper_user, validate_single_email
from commera.b2b.settings import get_b2b_settings
from commera.core import (
	_get_default_territory,
	add_portal_user_after_linking_contacts,
	get_customer_contact,
	get_default_customer_group,
	get_long_contact_name,
	get_user_by_email,
	get_user_email,
	system_user_session,
)
from commera.utils import get_store_company


def apply_for_b2b_account(
	company_name: str,
	contact_name: str,
	email: str | None = None,
	phone: str | None = None,
	tax_id: str | None = None,
	notes: str | None = None,
) -> dict:
	"""Register a Company Customer for B2B access; status is Pending or Approved per settings."""
	settings = get_b2b_settings()
	if not settings.enabled:
		frappe.throw(_("B2B accounts are not enabled for this store."))

	company_name = cstr(company_name).strip()
	contact_name = cstr(contact_name).strip()
	phone = cstr(phone).strip()
	tax_id = cstr(tax_id).strip()
	notes = cstr(notes).strip()

	if not company_name:
		frappe.throw(_("Please enter your company name."))
	if not contact_name:
		frappe.throw(_("Please enter a contact name."))

	is_signed_in = frappe.session.user != "Guest"
	resolved_email = get_user_email() if is_signed_in else cstr(email).strip().lower()
	validate_single_email(resolved_email)

	target_status = "Pending" if settings.require_account_approval else "Approved"
	first_name, _, last_name = contact_name.partition(" ")

	with system_user_session():
		user_name = frappe.session.user if is_signed_in else get_user_by_email(resolved_email)
		if not user_name:
			user_name = create_shopper_user(resolved_email, first_name, last_name or None)

		existing = get_customer_contact(resolved_email)
		if existing:
			customer = frappe.get_doc("Customer", existing[0])
			if customer.get("custom_b2b_status") == "Approved":
				return _application_response(customer, already_approved=True)
			customer.customer_name = company_name
			customer.customer_type = "Company"
			if tax_id:
				customer.tax_id = tax_id
			if phone:
				customer.mobile_no = phone
			customer.custom_b2b_status = target_status
			customer.custom_b2b_notes = notes
			if target_status == "Approved" and settings.allow_invoice_checkout:
				customer.custom_b2b_allow_net_terms = 1
			customer.flags.ignore_mandatory = True
			customer.save(ignore_permissions=True)
			if not frappe.db.exists("Portal User", {"parent": customer.name, "user": user_name}):
				add_portal_user_after_linking_contacts(customer, user_name)
		else:
			customer = _create_b2b_customer(
				company_name=company_name,
				email=resolved_email,
				first_name=first_name,
				last_name=last_name,
				phone=phone,
				tax_id=tax_id,
				notes=notes,
				status=target_status,
				allow_net_terms=target_status == "Approved" and settings.allow_invoice_checkout,
				portal_user=user_name,
			)

	return _application_response(customer, already_approved=False)


def _create_b2b_customer(
	*,
	company_name: str,
	email: str,
	first_name: str,
	last_name: str,
	phone: str,
	tax_id: str,
	notes: str,
	status: str,
	allow_net_terms: bool,
	portal_user: str,
):
	customer = frappe.new_doc("Customer")
	customer.update(
		{
			"customer_name": company_name,
			"customer_type": "Company",
			"customer_group": get_default_customer_group(),
			"territory": _get_default_territory(),
			"tax_id": tax_id or None,
			"mobile_no": phone or None,
			"custom_b2b_status": status,
			"custom_b2b_allow_net_terms": cint(allow_net_terms),
			"custom_b2b_notes": notes,
		}
	)
	customer.flags.ignore_mandatory = True
	customer.insert(ignore_permissions=True)
	add_portal_user_after_linking_contacts(customer, portal_user)

	contact = frappe.new_doc("Contact")
	contact.update(
		{
			"first_name": first_name,
			"last_name": last_name or None,
			"user": portal_user,
			"email_ids": [{"email_id": email, "is_primary": 1}],
			**({"phone_nos": [{"phone": phone, "is_primary_mobile_no": 1}]} if phone else {}),
		}
	)
	contact.append("links", {"link_doctype": "Customer", "link_name": customer.name})
	contact.flags.ignore_mandatory = True
	contact.insert(ignore_permissions=True, set_name=get_long_contact_name(contact))
	customer.db_set("customer_primary_contact", contact.name, update_modified=False)
	customer.db_set("email_id", email, update_modified=False)
	return customer


def _application_response(customer, *, already_approved: bool) -> dict:
	status = cstr(customer.custom_b2b_status)
	return {
		"customer": customer.name,
		"company_name": customer.customer_name,
		"status": status,
		"already_approved": already_approved,
		"message": (
			_("Your B2B account is already approved.")
			if already_approved
			else (
				_("Your B2B account is approved. Sign in to view wholesale pricing.")
				if status == "Approved"
				else _("Your B2B application was submitted and is waiting for approval.")
			)
		),
	}


def get_customer_credit_summary(customer: str, company: str | None = None) -> dict:
	"""Read ERPNext credit limit and outstanding balance for a Customer."""
	company = company or get_store_company()
	if not (customer and company):
		return {"credit_limit": 0.0, "outstanding": 0.0, "available": None, "bypass": False}

	from erpnext.selling.doctype.customer.customer import get_credit_limit, get_customer_outstanding

	credit_limit = flt(get_credit_limit(customer, company))
	outstanding = flt(get_customer_outstanding(customer, company))
	bypass = bool(
		frappe.db.get_value(
			"Customer Credit Limit",
			{"parent": customer, "parenttype": "Customer", "company": company},
			"bypass_credit_limit_check",
		)
	)
	return {
		"credit_limit": credit_limit,
		"outstanding": outstanding,
		"available": max(credit_limit - outstanding, 0.0) if credit_limit > 0 else None,
		"bypass": bypass,
	}


def check_b2b_credit_limit(
	customer: str,
	company: str,
	additional_amount: float = 0.0,
	currency: str | None = None,
	*,
	for_quote: bool = False,
):
	"""Refuse Pay on Invoice checkout or quote acceptance when the order exceeds an active credit limit."""
	summary = get_customer_credit_summary(customer, company)
	if summary["credit_limit"] <= 0 or summary["bypass"]:
		return
	projected = flt(summary["outstanding"]) + flt(additional_amount)
	if projected > flt(summary["credit_limit"]):
		available = max(flt(summary["credit_limit"]) - flt(summary["outstanding"]), 0.0)
		msg = (
			_(
				"This quote exceeds your available credit limit ({0}). Contact the seller to adjust payment terms or credit limit."
			)
			if for_quote
			else _(
				"This order exceeds your available credit limit ({0}). Please pay by another method or request a quote."
			)
		)
		frappe.throw(
			msg.format(fmt_money(available, currency=currency)),
			title=_("Credit Limit Exceeded"),
		)
