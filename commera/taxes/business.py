"""A buyer's legal name and tax ID for the invoice: on the cart, order and invoice only, never on their
Customer or a saved address. Checkout checks the tax ID offline; portal lookups wait for confirmation."""

import frappe
from frappe import _
from frappe.utils import cstr

from commera.taxes.regional import india
from commera.taxes.tax_ids import validate_tax_id

NAME_FIELD = "commera_billing_name"
TAX_ID_FIELD = "commera_billing_tax_id"


def set_billing_identity(quotation, identity: dict | None):
	"""`identity` is {"name", "tax_id"}; without a tax ID the order bills a person."""
	identity = identity if isinstance(identity, dict) else {}
	tax_id = cstr(identity.get("tax_id")).strip()
	name = cstr(identity.get("name")).strip()[:140] or None
	if tax_id:
		tax_id = validate_tax_id(tax_id, **get_tax_id_rules(quotation))
	quotation.set(NAME_FIELD, name if tax_id else None)
	quotation.set(TAX_ID_FIELD, tax_id or None)
	if india.is_installed() and not quotation.custom_is_store_pickup:
		india.use_address_without_gstin(quotation)


def get_tax_id_rules(quotation) -> dict:
	"""A GSTIN is checked when an Indian seller bills an Indian address, or a pickup at its Indian store."""
	if not india.is_indian_company(quotation.company):
		return {"is_gstin": False}
	if quotation.custom_is_store_pickup:
		return {"is_gstin": True}
	state, country = frappe.db.get_value("Address", quotation.customer_address, ["state", "country"]) or (
		None,
		None,
	)
	if country != "India":
		return {"is_gstin": False}
	return {"is_gstin": True, "state_code": india.get_state_code(state)}


def get_billing_identity_input(quotation) -> dict | None:
	"""What checkout shows again when the buyer comes back to the address step."""
	tax_id = quotation.get(TAX_ID_FIELD)
	return {"name": quotation.get(NAME_FIELD) or "", "tax_id": tax_id} if tax_id else None


def attach_to_order(doc) -> str | None:
	"""Run when the order is confirmed, before the document submits. Returns a staff note on failure."""
	if india.is_installed() and india.is_indian_company(doc.company):
		return india.attach_business_address(doc)
	return None


def attach_on_confirmation(doc, method=None):
	"""Sales Order before_validate. A store order is confirmed when it submits: at payment, or when the
	merchant confirms COD. Its GSTIN attaches only then, so no draft reaches India Compliance's portal checks."""
	from commera.sdk import STORE_ORDER_TYPE

	if doc.get("_action") != "submit" or doc.order_type != STORE_ORDER_TYPE:
		return
	try:
		note = attach_to_order(doc)
	except Exception:
		# A paid order is placed even so; the merchant sees the note.
		frappe.log_error("Billing identity failed", reference_doctype=doc.doctype, reference_name=doc.name)
		note = _("The buyer's business details could not be attached to the billing address.")
	# The order is saved as a draft before it submits, so the note can name it; it rolls back with it.
	note_order(doc, note)


def note_order(sales_order, note: str | None):
	if note:
		sales_order.add_comment("Comment", note)


def validate_identity_fields(doc, method=None):
	"""A Desk user can edit them on a draft; keep the tax ID in one spelling."""
	if doc.get(TAX_ID_FIELD):
		doc.set(TAX_ID_FIELD, "".join(cstr(doc.get(TAX_ID_FIELD)).split()).upper())
	elif doc.get(NAME_FIELD):
		frappe.throw(_("Add the buyer's tax ID, or clear the business name."), title=_("Missing Tax ID"))
