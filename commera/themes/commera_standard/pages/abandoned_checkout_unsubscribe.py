from frappe import _

from commera.discovery import seo
from commera.www import abandoned_checkout_unsubscribe

no_cache = True


def get_context(context):
	abandoned_checkout_unsubscribe.get_context(context)
	context.seo = seo.build_page_seo({"noindex": 1}, display_name=_("Unsubscribe from checkout reminders"))
	return context
