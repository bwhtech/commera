from frappe import _

from commera.builder_themes.cards import get_cards
from commera.catalog.option_filters import OPTION_PARAM_PREFIX
from commera.sdk import catalog
from commera.storefront.product_listing import ProductListing


class Listing:
	"""The product listing as a Builder page binds it: display-ready values, with a finished URL for every
	filter, sort, and page."""

	def __init__(self, form: dict):
		self.listing = ProductListing(form)

	def get_data(self) -> dict:
		results = self.listing.get_results()
		active_filters = self.get_active_filters(results["facets"]["price"]["currency"])
		return {
			"title": self.get_title(),
			"query": self.listing.query,
			"total": results["total"],
			"is_empty": not results["total"],
			"products": get_cards(results["products"]),
			"collections": self.get_collection_links(),
			"filters": self.get_filters(results["facets"]),
			"active_filters": active_filters,
			"has_active_filters": bool(active_filters),
			"clear_filters_url": self.listing.get_reset_url(subcategory=None),
			"sort_options": [
				{
					"label": label,
					"url": self.listing.get_url(sort_by=key),
					"is_active": key == self.listing.selected.sort_by,
				}
				for key, label in self.listing.sort_options
			],
			"pagination": self.get_pagination(max(self.listing.get_last_page(results["total"]), 1)),
		}

	def get_title(self) -> str:
		if self.listing.query:
			return _("Results for “{0}”").format(self.listing.query)
		collection = self.listing.subcollection or self.listing.collection
		return collection["title"] if collection else _("All products")

	def get_collection_links(self) -> list[dict]:
		current = self.listing.collection_handle
		links = [{"title": _("All products"), "url": self.get_collection_url(None), "is_active": not current}]
		for collection in catalog.list_collections():
			links.append(
				{
					"title": collection["title"],
					"url": self.get_collection_url(collection["handle"]),
					"is_active": collection["handle"] == current,
				}
			)
		return links

	def get_collection_url(self, handle: str | None) -> str:
		# A subcategory belongs to the collection the shopper leaves.
		return self.listing.get_url(category=handle, subcategory=None)

	def get_filters(self, facets: dict) -> list[dict]:
		filters = [
			(
				f"{OPTION_PARAM_PREFIX}{option['name']}",
				catalog.translate_term(option["name"]),
				option["values"],
			)
			for option in facets.get("options", [])
		]
		filters.append(("brands", _("Brand"), facets.get("brands")))
		return [
			{"name": label, "values": values}
			for key, label, facets_of_filter in filters
			if (values := self.get_filter_values(key, facets_of_filter or []))
		]

	def get_filter_values(self, key: str, facets: list[dict]) -> list[dict]:
		return [
			self.get_filter_value(key, facet)
			for facet in facets
			if facet["count"] or facet["value"] in self.get_selected(key)
		]

	def get_filter_value(self, key: str, facet: dict) -> dict:
		selected = self.get_selected(key)
		is_active = facet["value"] in selected
		if is_active:
			toggled_url = self.listing.get_url_without(key, selected, facet["value"])
		else:
			toggled_url = self.listing.get_url(**{key: ",".join([*selected, facet["value"]])})
		return {
			"label": facet["value"],
			"count": facet["count"],
			"url": toggled_url,
			"is_active": is_active,
		}

	def get_selected(self, key: str) -> list[str]:
		if key.startswith(OPTION_PARAM_PREFIX):
			return self.listing.selected.options.get(key.removeprefix(OPTION_PARAM_PREFIX), [])
		return self.listing.selected[key]

	def get_active_filters(self, currency: str) -> list[dict]:
		chips = [*self.get_subcategory_chips(), *self.listing.get_chips(currency)]
		return [{"label": chip["label"], "url": chip["url"]} for chip in chips]

	def get_subcategory_chips(self) -> list[dict]:
		handles = self.listing.subcategories
		return [
			{
				"label": subcollection["title"],
				"url": self.listing.get_url_without("subcategory", handles, handle),
			}
			for handle in handles
			if (subcollection := catalog.get_subcollection(handle))
		]

	def get_pagination(self, last_page: int) -> dict:
		return {
			"page": self.listing.page,
			"last_page": last_page,
			"has_pages": last_page > 1,
			"has_previous": self.listing.page > 1,
			"previous_url": self.listing.get_url(page=self.listing.page - 1) if self.listing.page > 1 else "",
			"has_next": self.listing.page < last_page,
			"next_url": self.listing.get_url(page=self.listing.page + 1)
			if self.listing.page < last_page
			else "",
			"pages": [
				{
					"number": number,
					"url": self.listing.get_url(page=number),
					"is_current": number == self.listing.page,
				}
				for number in range(1, last_page + 1)
			],
		}
