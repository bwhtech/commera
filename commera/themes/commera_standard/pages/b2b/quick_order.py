from frappe import _

from commera.b2b.settings import get_b2b_context
from commera.seo import apply_title_template, default_seo

no_cache = True


def get_context(context):
	context.b2b = get_b2b_context()
	context.seo = {**default_seo(), "title": apply_title_template(_("Quick order")), "noindex": True}
	return context
