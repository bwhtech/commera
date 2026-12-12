from math import ceil
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.utils.data import cint, cstr, flt

from commera.sdk import catalog
from commera.sdk.format import money_html, url

PAGE_SIZE = 24
LIST_FILTERS = ("sizes", "colors", "brands")
LISTING_SSR_QUERY_PARAMS = frozenset(
	{
		"sort_by",
		"page",
		"brands",
		"colors",
		"sizes",
		"has_discount",
	}
)
COLLECTION_SSR_QUERY_PARAMS = LISTING_SSR_QUERY_PARAMS | frozenset({"category"})


def populate_listing_context(
	context,
	*,
	base_path="/products",
	allow_search=True,
	allow_collection=True,
	page_size=PAGE_SIZE,
):
	form = frappe.form_dict
	context.listing_base_path = base_path
	context.listing_path = url(base_path)
	context.query = cstr(form.get("search")).strip() if allow_search else ""
	context.collection = (
		catalog.get_collection(form.get("category")) if (allow_collection and form.get("category")) else None
	)
	context.selected = get_selected_filters(form)
	context.subcategory = cstr(form.get("subcategory")) if allow_collection else ""
	context.subcollection = catalog.get_subcollection(context.subcategory) if allow_collection else None
	context.sort_options = get_sort_options(bool(context.query))
	sort = (
		form.get("sort_by")
		if form.get("sort_by") in dict(context.sort_options)
		else context.sort_options[0][0]
	)
	context.selected.sort_by = sort

	arguments = {
		"brands": context.selected.brands,
		"colors": context.selected.colors,
		"sizes": context.selected.sizes,
		"min_price": context.selected.min,
		"max_price": context.selected.max,
		"on_sale": context.selected.has_discount,
		"sort": sort,
		"page": max(cint(form.get("page")), 1),
		"page_size": page_size,
	}
	if context.query:
		context.listing = catalog.search(context.query, **arguments)
	else:
		context.listing = catalog.list_products(
			collection=context.collection["handle"] if context.collection else None,
			subcategories=[value for value in context.subcategory.split(",") if value],
			**arguments,
		)

	if not context.listing["products"] or (
		allow_collection and form.get("category") and not context.collection
	):
		context.skip_ssr_cache = True
	context.last_page = ceil(context.listing["total"] / page_size)
	context.page_url = lambda page: get_listing_url(context, page=page)
	context.chips = get_chips(context)
	context.reset_url = get_listing_url(
		context, **dict.fromkeys((*LIST_FILTERS, "min", "max", "has_discount"))
	)
	return context


def get_selected_filters(form):
	return frappe._dict(
		{key: [value for value in cstr(form.get(key)).split(",") if value] for key in LIST_FILTERS},
		min=flt(form.get("min")) if form.get("min") else None,
		max=flt(form.get("max")) if form.get("max") else None,
		has_discount=form.get("has_discount") == "1",
	)


def get_sort_options(is_search):
	options = [
		("new_arrival", _("Newest")),
		("price_low", _("Price, low to high")),
		("price_high", _("Price, high to low")),
		("discount", _("Biggest discount")),
		("name", _("Name")),
	]
	return [("default", _("Relevance")), *options] if is_search else options


def get_listing_url(context, **overrides):
	values = {
		"search": context.query,
		"category": context.collection["handle"] if context.collection else None,
		"subcategory": context.subcategory,
		**{key: ",".join(context.selected[key]) for key in LIST_FILTERS},
		"min": context.selected.min,
		"max": context.selected.max,
		"has_discount": "1" if context.selected.has_discount else None,
		"sort_by": context.selected.sort_by
		if context.selected.sort_by != context.sort_options[0][0]
		else None,
		**overrides,
	}
	if values.get("page") == 1:
		values["page"] = None
	query_string = urlencode({key: value for key, value in values.items() if value not in (None, "")})
	path = url(context.get("listing_base_path") or "/products")
	return f"{path}?{query_string}" if query_string else path


def get_chips(context):
	chips = [
		{
			"label": value,
			"url": get_listing_url(
				context, **{key: ",".join(other for other in context.selected[key] if other != value)}
			),
		}
		for key in LIST_FILTERS
		for value in context.selected[key]
	]
	if context.selected.min is not None or context.selected.max is not None:
		price_label = get_price_label(context.selected, context.listing["facets"]["price"]["currency"])
		chips.append(
			{
				# The price label is formatter HTML (sign plus a hidden code); other labels are plain text.
				"label": frappe.utils.strip_html(price_label),
				"html": price_label,
				"url": get_listing_url(context, min=None, max=None),
			}
		)
	if context.selected.has_discount:
		chips.append({"label": _("On sale"), "url": get_listing_url(context, has_discount=None)})
	return chips


def get_price_label(selected, currency):
	if selected.max is None:
		return frappe.utils.escape_html(_("From {0}")).format(money_html(selected.min, currency))
	if selected.min is None:
		return frappe.utils.escape_html(_("Up to {0}")).format(money_html(selected.max, currency))
	return frappe.utils.escape_html(_("{0} to {1}")).format(
		money_html(selected.min, currency), money_html(selected.max, currency)
	)
