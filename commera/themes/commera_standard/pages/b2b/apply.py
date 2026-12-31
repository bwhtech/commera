from frappe import _

from commera.b2b.settings import get_b2b_context
from commera.discovery.seo import apply_title_template, default_seo
from commera.sdk import account

no_cache = True


def get_context(context):
	# The route requires a session, so the applicant is always the signed-in shopper.
	context.b2b = get_b2b_context()
	context.applicant = account.get_profile()
	context.seo = {**default_seo(), "title": apply_title_template(_("Wholesale")), "noindex": True}
	return context
