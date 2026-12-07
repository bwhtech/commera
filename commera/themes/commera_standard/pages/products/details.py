from urllib.parse import urlencode

import frappe
from frappe import _

from commera import product_schema, seo
from commera.localization import get_localization
from commera.sdk import catalog, wishlist
from commera.sdk.format import product_url, url

cacheable_ssr = True
ssr_query_params = frozenset({"size"})


def get_context(context):
	product = catalog.get_product(frappe.form_dict.get("route"), frappe.form_dict.get("size"))
	if not product:
		raise frappe.PageDoesNotExistError

	context.product = product
	context.in_wishlist = frappe.session.user != "Guest" and product["id"] in {
		card["id"] for card in wishlist.get_wishlist()["products"]
	}
	context.breadcrumb_links = [
		{"label": _("Home"), "url": url("/")},
		*(
			[
				{
					"label": product["collection"]["title"],
					"url": url(f"/products?{urlencode({'category': product['collection']['handle']})}"),
				}
			]
			if product["collection"]
			else []
		),
		{"label": product["title"]},
	]
	add_seo(context, product)
	return context


def add_seo(context, product):
	record = frappe.get_cached_value(
		"Style Attribute Variant",
		product["id"],
		("configurator", "attribute_value", "json_ld", "item_style"),
		as_dict=True,
	)
	variant_fields = {
		"name": product["id"],
		"route": product["handle"],
		"color": product_schema.get_color(record),
		# The merchant's own JSON-LD wins over the generated one.
		"json_ld": record.json_ld if record else None,
		"display_name": product["title"],
		"meta_title": product["seo"]["title"] if product["seo"]["custom_title"] else None,
		"meta_description": product["seo"]["description"],
		"noindex": product["seo"]["noindex"],
	}
	product_fields = {
		"item_code": product["selected_variant_id"],
		"brand": product["vendor"],
		"description": frappe.utils.strip_html(product["description_html"]),
		"custom_product_category": frappe.get_cached_value(
			"Item", record.item_style, "custom_product_category"
		)
		if record
		else None,
	}
	# The size `?size=` picked, else the page's default one: the price and stock the page shows.
	selected = next(
		(variant for variant in product["variants"] if variant["id"] == product["selected_variant_id"]), None
	)
	price = selected["price"] if selected else product["price"]
	availability = "InStock" if (selected or product)["available"] else "OutOfStock"
	context.seo = seo.build_product_seo(
		variant_fields,
		product_fields,
		image_url=get_og_image_url(product["handle"]),
		price=price,
		availability=availability,
		currency=product["currency"],
	)
	context.json_ld = [
		seo.build_product_json_ld(
			variant_fields,
			product_fields,
			images=product["images"],
			price=price,
			availability=availability,
			currency=product["currency"],
			review_count=product["rating"]["count"],
			average_rating=product["rating"]["average"],
			variants=[{**variant, "sku": variant["id"]} for variant in product["variants"]],
		),
		seo.build_breadcrumb_json_ld(
			[
				{"label": crumb["label"], "href": crumb.get("url", product_url(product["handle"]))}
				for crumb in context.breadcrumb_links
			]
		),
	]


def get_og_image_url(handle):
	"""The card shows the store price, so a secondary market shares the card without one."""
	url = seo.get_product_og_image(handle)
	market = get_localization().market
	return url if not market or market.is_primary else f"{url}?price=none"
