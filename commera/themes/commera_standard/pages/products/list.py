from frappe import _

from commera import seo
from commera.sdk import catalog  # noqa: F401
from commera.shop_themes.listing import (
	COLLECTION_SSR_QUERY_PARAMS,
	LIST_FILTERS,  # noqa: F401
	PAGE_SIZE,
	get_chips,  # noqa: F401
	get_listing_url,  # noqa: F401
	get_price_label,  # noqa: F401
	get_selected_filters,  # noqa: F401
	get_sort_options,  # noqa: F401
	populate_listing_context,
)

cacheable_ssr = True
ssr_query_params = COLLECTION_SSR_QUERY_PARAMS


def get_context(context):
	populate_listing_context(context, base_path="/products", page_size=PAGE_SIZE)
	add_seo(context)
	return context


def add_seo(context):
	if context.query:
		context.seo = seo.build_page_seo({"noindex": 1}, display_name=_("Search: {0}").format(context.query))
		return

	title = context.collection["title"] if context.collection else ""
	breadcrumbs = [{"label": title or _("Products"), "href": ""}]
	context.seo = seo.build_collection_seo(
		title,
		breadcrumbs,
		total_count=context.listing["total"],
		category_doc=get_seo_overrides(context.collection),
		handle=context.collection["handle"] if context.collection else None,
	)
	context.json_ld = [
		seo.build_collection_json_ld(title, breadcrumbs, context.listing["total"]),
		seo.build_breadcrumb_json_ld(breadcrumbs),
	]


def get_seo_overrides(collection):
	if not collection:
		return None
	# Only a set meta title replaces the "Title | Store" template.
	return {
		"meta_title": collection["seo"]["title"] if collection["seo"]["custom_title"] else None,
		"meta_description": collection["seo"]["description"],
		"noindex": collection["seo"]["noindex"],
	}
