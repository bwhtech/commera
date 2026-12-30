from urllib.parse import urlencode

import frappe
from frappe.utils import cint, cstr, flt, get_url, getdate

from commera.catalog.swatches import COLOUR_ATTRIBUTE, DUPLICATE_COLOUR_ATTRIBUTE
from commera.localization import get_localization
from commera.localization.formatter import get_fraction_precision
from commera.localization.markets import get_store_country

NEW_CONDITION = "https://schema.org/NewCondition"
FINITE_RETURN_WINDOW = "https://schema.org/MerchantReturnFiniteReturnWindow"
SIZE_PROPERTY = "https://schema.org/size"
REVIEWS_IN_JSON_LD = 5
BEST_RATING = 5
COLOUR_ATTRIBUTES = {COLOUR_ATTRIBUTE.casefold(), DUPLICATE_COLOUR_ATTRIBUTE.casefold()}


def get_organization_id() -> str:
	return f"{get_url()}/#organization"


def get_seller(store_name: str) -> dict:
	return {"@type": "Organization", "@id": get_organization_id(), "name": store_name, "url": get_url()}


def get_return_policy() -> dict | None:
	"""The store's return window for the request's market. None when no window is set: unknown, not none."""
	return_days = cint(frappe.get_cached_doc("Commera Settings").return_period)
	countries = get_market_countries()
	if return_days <= 0 or not countries:
		return None
	return {
		"@type": "MerchantReturnPolicy",
		"applicableCountry": countries if len(countries) > 1 else countries[0],
		"returnPolicyCategory": FINITE_RETURN_WINDOW,
		"merchantReturnDays": return_days,
	}


def get_market_countries() -> list[str]:
	"""Uppercase ISO codes of the market's countries. The primary market has none: the store's own."""
	market = get_localization().market
	codes = market.countries if market and not market.is_primary else (get_store_country(),)
	return [code.upper() for code in codes if code]


def is_sellable(price) -> bool:
	"""Google's merchant listings reject a zero price, so a free size gets no offer."""
	return price is not None and flt(price) > 0


def get_size_url(url: str, size: str) -> str:
	return f"{url}?{urlencode({'size': size})}"


class OfferBuilder:
	"""Offers in one currency from the store: the seller and the return policy are read once."""

	def __init__(self, currency: str, store_name: str):
		self.currency = currency
		self.precision = get_fraction_precision(currency)
		self.seller = get_seller(store_name)
		self.return_policy = get_return_policy()

	def build(self, price, availability: str | None, url: str) -> dict:
		offer = {
			"@type": "Offer",
			"price": f"{flt(price, self.precision):.{self.precision}f}",
			"priceCurrency": self.currency,
			"url": url,
			"itemCondition": NEW_CONDITION,
			"seller": self.seller,
		}
		if availability:
			offer["availability"] = availability
		if self.return_policy:
			offer["hasMerchantReturnPolicy"] = self.return_policy
		return offer


def build_variants(
	group: dict, variants: list[dict], gtins: dict[str, str], offers: OfferBuilder
) -> list[dict]:
	"""One Product per sellable size, each with its own SKU, GTIN and offer on the size's URL."""
	products = []
	for variant in variants:
		url = get_size_url(group["url"], variant["size"])
		product = {
			"@type": "Product",
			"name": f"{group['name']} - {variant['title']}",
			"sku": variant["sku"],
			"size": variant["title"],
			"url": url,
			"offers": offers.build(variant["price"], variant["availability"], url),
		}
		if group["image"]:
			product["image"] = group["image"][:1]
		if gtin := gtins.get(variant["sku"]):
			product["gtin"] = gtin
		if group.get("color"):
			product["color"] = group["color"]
		products.append(product)
	return products


def build_reviews(reviews: list[dict]) -> list[dict]:
	"""The newest published reviews that carry a reviewer name and a 1 to 5 rating."""
	built = [json_ld for review in reviews if (json_ld := build_review(review))]
	return built[:REVIEWS_IN_JSON_LD]


def build_review(review: dict) -> dict | None:
	reviewer = cstr(review.get("reviewer")).strip()
	rating = cint(review.get("rating"))
	# An email is never a name.
	if not reviewer or "@" in reviewer or not 1 <= rating <= BEST_RATING:
		return None
	json_ld = {
		"@type": "Review",
		"author": {"@type": "Person", "name": reviewer},
		"reviewRating": {"@type": "Rating", "ratingValue": rating, "bestRating": BEST_RATING},
	}
	if review.get("creation"):
		json_ld["datePublished"] = str(getdate(review["creation"]))
	if title := cstr(review.get("review_title")).strip():
		json_ld["name"] = title
	# The comment is plain text: stripping tags would eat "S < M".
	if comment := cstr(review.get("comment")).strip():
		json_ld["reviewBody"] = comment
	return json_ld


def is_colour_attribute(attribute: str | None) -> bool:
	return cstr(attribute).strip().casefold() in COLOUR_ATTRIBUTES


def get_color(product_variant) -> str | None:
	"""The product's option value as a schema.org colour: only a colour axis names one, not Scent or Material."""
	# sdk.catalog imports this module through www.products.details and seo: import it where used.
	from commera.sdk.catalog import translate_term

	configurator = product_variant.get("configurator") if product_variant else None
	if not configurator:
		return None
	attribute = frappe.get_cached_value("Style Attribute Configurator", configurator, "item_attribute")
	return translate_term(product_variant.get("attribute_value")) if is_colour_attribute(attribute) else None


def get_size_variants(sizes: list[dict]) -> list[dict]:
	"""A product detail's sizes in the shape build_product_json_ld reads; price_sizes priced them."""
	from commera.sdk.catalog import translate_term

	return [
		{
			"sku": size["item_code"],
			"size": size["size"],
			"title": translate_term(size["size"]),
			"price": size.get("price"),
			"available": size.get("price") is not None and bool(size["stock_detail"].get("in_stock")),
		}
		for size in sizes
	]
