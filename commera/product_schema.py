from urllib.parse import urlencode

import frappe
from frappe.utils import cint, cstr, flt, get_url, getdate, strip_html_tags

from commera.localization import get_localization
from commera.localization.markets import get_store_country

NEW_CONDITION = "https://schema.org/NewCondition"
FINITE_RETURN_WINDOW = "https://schema.org/MerchantReturnFiniteReturnWindow"
SIZE_PROPERTY = "https://schema.org/size"
REVIEWS_IN_JSON_LD = 5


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


def build_offer(price, currency: str, availability: str | None, url: str, store_name: str) -> dict:
	offer = {
		"@type": "Offer",
		"price": f"{flt(price):.2f}",
		"priceCurrency": currency,
		"url": url,
		"itemCondition": NEW_CONDITION,
		"seller": get_seller(store_name),
	}
	if availability:
		offer["availability"] = availability
	if policy := get_return_policy():
		offer["hasMerchantReturnPolicy"] = policy
	return offer


def build_variants(
	group: dict, variants: list[dict], gtins: dict[str, str], currency: str, store_name: str
) -> list[dict]:
	"""One Product per sellable size, each with its own SKU, GTIN and offer on the size's URL."""
	products = []
	for variant in variants:
		url = f"{group['url']}?{urlencode({'size': variant['size']})}"
		product = {
			"@type": "Product",
			"name": f"{group['name']} - {variant['title']}",
			"sku": variant["sku"],
			"size": variant["title"],
			"image": group["image"][:1],
			"offers": build_offer(variant["price"], currency, variant["availability"], url, store_name),
		}
		if gtin := gtins.get(variant["sku"]):
			product["gtin"] = gtin
		if group.get("color"):
			product["color"] = group["color"]
		products.append(product)
	return products


def build_reviews(reviews: list[dict]) -> list[dict]:
	"""The newest published reviews that carry a reviewer name; an email is never a name."""
	named = [review for review in reviews if review["reviewer"] and "@" not in review["reviewer"]]
	return [
		{
			"@type": "Review",
			"author": {"@type": "Person", "name": review["reviewer"]},
			"reviewRating": {"@type": "Rating", "ratingValue": cint(review["rating"]), "bestRating": 5},
			"datePublished": str(getdate(review["creation"])),
			**({"name": review["review_title"]} if review.get("review_title") else {}),
			**(
				{"reviewBody": strip_html_tags(cstr(review["comment"])).strip()}
				if review.get("comment")
				else {}
			),
		}
		for review in named[:REVIEWS_IN_JSON_LD]
	]
