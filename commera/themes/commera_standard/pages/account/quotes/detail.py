import frappe
from frappe import _

from commera.b2b.quotes import format_quote_detail, get_quote_address_countries, load_buyer_quote
from commera.checkout.prices import get_document_market
from commera.localization.address_countries import AddressCountries
from commera.sdk.shop import get_country_options


def get_context(context):
	quote_name = (frappe.form_dict.get("id") or "").strip()
	context.title = _("Quote")
	context.quote = None
	context.quote_error = ""
	if not quote_name:
		context.quote_error = _("Quote not found.")
		return
	try:
		quotation, _customer = load_buyer_quote(quote_name)
		detail = format_quote_detail(quotation, for_buyer=True)
		if detail.get("checkout", {}).get("needs_address"):
			countries = AddressCountries.of(get_document_market(quotation))
			options = get_quote_address_countries(quotation)
			context.countries = get_country_options(options)
			default = countries.default_country()
			context.default_country = default if any(row["name"] == default for row in options) else ""
		context.quote = detail
		context.title = _("Quote {0}").format(detail["display_id"])
	except frappe.PermissionError:
		context.quote_error = _("You don't have access to this quote.")
	except frappe.DoesNotExistError:
		context.quote_error = _("Quote not found.")
