import frappe

from commera.sdk.format import money_html
from commera.storefront.product_listing import PAGE_SIZE, ProductListing, get_price_message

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
	"""The product listing as a theme's Jinja templates read it."""
	listing = ProductListing(
		frappe.form_dict,
		base_path=base_path,
		allow_search=allow_search,
		allow_collection=allow_collection,
		page_size=page_size,
	)
	results = listing.get_results()
	if not results["products"] or listing.is_collection_missing:
		context.skip_ssr_cache = True
	context.update(
		{
			"listing_base_path": base_path,
			"listing_path": listing.path,
			"query": listing.query,
			"collection": listing.collection,
			"selected": listing.selected,
			"subcategory": listing.subcategory,
			"subcollection": listing.subcollection,
			"sort_options": listing.sort_options,
			"listing": results,
			"last_page": listing.get_last_page(results["total"]),
			"page_url": lambda page: listing.get_url(page=page),
			"chips": get_chips(listing, results["facets"]["price"]["currency"]),
			"reset_url": listing.get_reset_url(),
		}
	)
	return context


def get_chips(listing: ProductListing, currency: str) -> list[dict]:
	chips = listing.get_chips(currency)
	for chip in chips:
		if chip["key"] == "price":
			# The price label is formatter HTML (sign plus a hidden code); other labels are plain text.
			chip["html"] = get_price_label(listing.selected, currency)
			chip["label"] = frappe.utils.strip_html(chip["html"])
	return chips


def get_price_label(selected, currency):
	message, amounts = get_price_message(selected)
	return frappe.utils.escape_html(message).format(*(money_html(amount, currency) for amount in amounts))
