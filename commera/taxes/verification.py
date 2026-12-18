"""Check a buyer's GSTIN on the GST portal once their order is confirmed, never before. It only reports:
a problem becomes a note on the Sales Order, and amounts, addresses and the Customer stay as accepted."""

import frappe
from frappe import _
from frappe.utils import cstr

from commera.taxes.business import NAME_FIELD, TAX_ID_FIELD
from commera.taxes.regional import india
from commera.taxes.tax_ids import is_gstin

CACHE_KEY = "commera:gstin_check:{}"
CACHE_SECONDS = 24 * 60 * 60


def schedule_gstin_check(sales_order: str):
	"""A `commera_order_confirmed` handler: it runs after the confirming commit."""
	values = frappe.db.get_value("Sales Order", sales_order, ["company", TAX_ID_FIELD], as_dict=True)
	# Only a GSTIN goes to the GST portal; a foreign tax ID never does.
	if not values or not is_gstin(values.get(TAX_ID_FIELD)):
		return
	if not india.is_gst_registered(values.company) or not india.can_look_up_gstin():
		return
	frappe.enqueue(
		"commera.taxes.verification.check_order_gstin",
		queue="short",
		job_id=f"commera-gstin-check-{sales_order}",
		deduplicate=True,
		sales_order=sales_order,
	)


def check_order_gstin(sales_order: str):
	values = frappe.db.get_value("Sales Order", sales_order, [TAX_ID_FIELD, NAME_FIELD], as_dict=True)
	gstin = values and values.get(TAX_ID_FIELD)
	if not gstin:
		return
	info = get_gstin_info(gstin)
	order = frappe.get_doc("Sales Order", sales_order)
	if not info:
		order.add_comment(
			"Info",
			_(
				"GSTIN {0} could not be checked because the GST portal did not respond. Check it in ERP."
			).format(gstin),
		)
		return
	order.add_comment("Info", describe_check(gstin, info, values.get(NAME_FIELD)))


def get_gstin_info(gstin: str) -> dict:
	"""One portal lookup per GSTIN a day, however many orders name it."""
	key = CACHE_KEY.format(gstin)
	if cached := frappe.cache.get_value(key):
		return cached
	info = india.look_up_gstin(gstin)
	if info:
		frappe.cache.set_value(key, info, expires_in_sec=CACHE_SECONDS)
	return info


def describe_check(gstin: str, info: dict, entered_name: str | None) -> str:
	status = cstr(info.get("status")).strip() or _("Unknown")
	portal_name = cstr(info.get("business_name") or info.get("legal_name")).strip()
	problems = []
	if status.casefold() != "active":
		problems.append(_("its registration is {0}").format(status))
	if entered_name and not is_same_name(entered_name, info):
		problems.append(_("the GST portal names {0}, not {1}").format(portal_name, entered_name))
	if problems:
		return _("Review GSTIN {0} before issuing a tax invoice: {1}.").format(gstin, "; ".join(problems))
	return _("GSTIN {0} checked on the GST portal: {1}, {2}.").format(gstin, status, portal_name)


def is_same_name(entered: str, info: dict) -> bool:
	names = {normalize(info.get(key)) for key in ("business_name", "legal_name", "trade_name")}
	return normalize(entered) in names - {""}


def normalize(name: str | None) -> str:
	return " ".join("".join(c for c in cstr(name).casefold() if c.isalnum() or c.isspace()).split())
