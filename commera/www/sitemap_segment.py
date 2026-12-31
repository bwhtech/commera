import frappe
from frappe.utils.data import cint

from commera.discovery.sitemap import (
	DEFAULT_URLS_PER_SITEMAP,
	SEGMENT_CONFIG,
	URL_SAFE_CHARACTERS,
	add_localized,
	format_lastmod,
	get_docs_per_page,
	get_homepage_slots,
	get_segment_filters,
	get_urls_per_page,
	latest_lastmod,
	segment_page_count,
)
from commera.localization.urls import SiteLocales

__all__ = [
	"DEFAULT_URLS_PER_SITEMAP",
	"SEGMENT_CONFIG",
	"URL_SAFE_CHARACTERS",
	"add_localized",
	"format_lastmod",
	"get_context",
	"get_docs_per_page",
	"get_homepage_slots",
	"get_segment_filters",
	"get_urls_per_page",
	"latest_lastmod",
	"segment_page_count",
]


def get_context(context):
	# Stay out of the page cache so freshly published routes appear promptly.
	context.no_cache = 1

	seg_type = frappe.form_dict.get("seg_type")
	page = cint(frappe.form_dict.get("page"))

	urls = []
	context.urls = urls

	config = SEGMENT_CONFIG.get(seg_type)
	if not config or page < 1:
		return

	locales = SiteLocales.load()
	docs_per_page = get_docs_per_page(locales)
	homepage = get_homepage_slots(config)
	start = (page - 1) * docs_per_page
	if start < homepage:
		add_localized(urls, "/", None, config["changefreq"], config["priority"], locales)

	# A page length of 0 means no limit.
	length = docs_per_page - max(homepage - start, 0)
	if length < 1:
		return
	route_field = config["route_field"]
	rows = frappe.get_all(
		config["doctype"],
		filters=get_segment_filters(config),
		fields=[route_field, "modified"],
		# The name breaks ties, so a bulk update cannot shuffle a route between pages.
		order_by="modified desc, name desc",
		limit_start=max(start - homepage, 0),
		limit_page_length=length,
	)
	for row in rows:
		route = row.get(route_field)
		add_localized(
			urls,
			config["build_path"](route),
			format_lastmod(row.modified),
			config["changefreq"],
			config["priority"],
			locales,
		)
