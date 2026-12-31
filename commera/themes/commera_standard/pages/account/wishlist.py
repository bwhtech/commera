from frappe import _

from commera.discovery.seo import apply_title_template, default_seo

no_cache = True


def get_context(context):
	context.seo = {**default_seo(), "title": apply_title_template(_("Wishlist")), "noindex": True}
	return context
