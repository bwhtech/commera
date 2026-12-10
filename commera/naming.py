import frappe
from frappe.model.naming import NamingSeries

TRANSACTION_SERIES = {
	"Quotation": "CART-.#####",
	"Sales Order": "ORD-.#####",
	"Sales Invoice": "INV-.TFY.-.####",
	"Delivery Note": "DN-.#####",
	"Payment Entry": "PAY-.TFY.-.#####",
	"Stock Entry": "STE-.#####",
}
RETURN_SERIES = {"Sales Invoice": "CN-.TFY.-.####", "Delivery Note": "DNR-.#####"}
FIRST_ORDER_NUMBER = 1001


def add_naming_series():
	naming_settings = frappe.get_single("Document Naming Settings")
	for doctype, series in TRANSACTION_SERIES.items():
		options = naming_settings.get_options_list(get_series_options(doctype))
		if series in options:
			continue

		ours = [series, RETURN_SERIES.get(doctype)]
		options = [option for option in ours if option] + options
		naming_settings.set_series_options_in_meta(doctype, "\n".join(options))

	order_series = NamingSeries(TRANSACTION_SERIES["Sales Order"])
	if not order_series.get_current_value():
		order_series.update_counter(FIRST_ORDER_NUMBER - 1)


def get_series_options(doctype: str) -> str:
	return frappe.get_meta(doctype).get_field("naming_series").options or ""


def set_return_series(doc, method=None):
	return_series = RETURN_SERIES.get(doc.doctype)
	if not doc.is_return or doc.naming_series != TRANSACTION_SERIES[doc.doctype]:
		return
	if return_series in get_series_options(doc.doctype).split("\n"):
		doc.naming_series = return_series
