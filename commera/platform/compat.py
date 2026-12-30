import frappe
from frappe.query_builder.functions import Cast, Lower
from pypika.terms import Function


def sha256_sql(value):
	"""Hex SHA-256 of `value` in SQL, matching hashlib.sha256 for text and JSON columns."""
	if frappe.db.db_type == "postgres":
		# Postgres has no SHA2() and rejects convert_to() on json columns without a TEXT cast.
		return Function(
			"ENCODE",
			Function("SHA256", Function("CONVERT_TO", Cast(value, "TEXT"), "UTF8")),
			"hex",
		)
	return Function("SHA2", value, 256)


def find_name_ignoring_case(doctype: str, name: str) -> str | None:
	if frappe.db.db_type != "postgres":
		return frappe.db.get_value(doctype, name, "name")
	table = frappe.qb.DocType(doctype)
	rows = (
		frappe.qb.from_(table)
		.select(table.name)
		.where(Lower(table.name) == name.lower())
		.limit(1)
		.run(pluck=True)
	)
	return rows[0] if rows else None


try:
	from erpnext.stock.doctype.shipment.shipment import is_linked_to_party
except ImportError:

	def is_linked_to_party(doctype, name, party_type, party):
		return bool(
			frappe.db.exists(
				"Dynamic Link",
				{"parenttype": doctype, "parent": name, "link_doctype": party_type, "link_name": party},
			)
		)


# ERPNext moved its transaction mappers to a sibling `mapper` module; both layouts are in the wild.
try:
	from erpnext.selling.doctype.quotation.mapper import _make_sales_order
except ImportError:
	from erpnext.selling.doctype.quotation.quotation import _make_sales_order

try:
	from erpnext.selling.doctype.sales_order.mapper import make_delivery_note, make_sales_invoice
except ImportError:
	from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note, make_sales_invoice

try:
	from erpnext.accounts.doctype.sales_invoice.mapper import make_sales_return
except ImportError:
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

try:
	from erpnext.stock.doctype.delivery_note.mapper import make_sales_return as make_delivery_note_return
except ImportError:
	from erpnext.stock.doctype.delivery_note.delivery_note import (
		make_sales_return as make_delivery_note_return,
	)


# ERPNext 16 keeps these checks on the document; the validator class exists from 17.
try:
	from erpnext.accounts.services.party_validation import PartyValidator
except ImportError:

	def PartyValidator(invoice):
		return invoice


try:
	from erpnext.accounts.services.payment_schedule import PaymentScheduleService

	def set_payment_schedule(doc):
		PaymentScheduleService(doc).set_payment_schedule()

except ImportError:

	def set_payment_schedule(doc):
		doc.set_payment_schedule()


try:
	from erpnext.accounts.default_accounts import get_default_account, get_purpose_by_fieldname

	def get_company_account(company: str | None, fieldname: str) -> str | None:
		return get_default_account(company, get_purpose_by_fieldname(fieldname))

except ImportError:

	def get_company_account(company: str | None, fieldname: str) -> str | None:
		return frappe.get_cached_value("Company", company, fieldname)
