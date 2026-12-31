import frappe
from frappe import _

from commera.discovery import seo
from commera.localization import get_request_path
from commera.sdk import shop
from commera.sdk.format import url

cacheable_ssr = True
ssr_query_params = frozenset()


def get_context(context):
	page = shop.get_page(frappe.form_dict.get("route"))
	if not page:
		raise frappe.DoesNotExistError

	og_image = frappe.db.get_value("Shop Web Page", {"route": page["handle"]}, "og_image")
	context.page = page
	context.breadcrumbs = [
		{"label": _("Home"), "url": url("/")},
		{"label": page["title"]},
	]
	context.seo = seo.build_page_seo(
		{
			# Only a set meta title replaces the "Title | Store" template.
			"meta_title": page["seo"]["title"] if page["seo"]["custom_title"] else None,
			"meta_description": page["seo"]["description"],
			"og_image": og_image,
			"noindex": page["seo"]["noindex"],
		},
		display_name=page["title"],
	)
	context.json_ld = [
		seo.build_breadcrumb_json_ld(
			[
				{"label": _("Home"), "href": url("/")},
				{"label": page["title"], "href": get_request_path() or url(f"/{page['handle']}")},
			]
		)
	]
	return context
