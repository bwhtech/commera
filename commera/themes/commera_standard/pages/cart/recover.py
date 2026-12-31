from frappe import _

from commera.discovery import seo
from commera.www.cart import recover

no_cache = True


def get_context(context):
	recover.get_context(context)
	context.seo = seo.build_page_seo({"noindex": 1}, display_name=_("Restore your cart"))
	return context
