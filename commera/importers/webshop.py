import re
from urllib.parse import quote

import click
import frappe
from frappe import _
from frappe.installer import parse_app_name, remove_from_installed_apps
from frappe.query_builder.functions import Count
from frappe.utils import create_batch, flt, now, strip_html
from frappe.website.utils import clear_website_cache

from commera.catalog.collection_products import CATEGORY, add_category_collection, add_collection_products
from commera.commera.doctype.product_review.product_review import (
	get_review_name,
	write_variant_rating,
)
from commera.localization.routing import is_page_path
from commera.platform.db import get_rows
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE
from commera.shop_themes.route_patterns import RESERVED_PATH_SEGMENTS
from commera.storefront.access import STOREFRONT_SEGMENTS, is_storefront_path

PRODUCT_DOCTYPE = "Style Attribute Variant"
WEBSHOP_DOCTYPES = ("Website Item", "Item Review", "Wishlist")
PAYMENTS_MODULE = "Payment Gateways"
PRODUCT_ROUTE_PREFIX = "products/"
LISTING_ROUTES = ("all-products", "shop-by-category")
REDIRECT_DOCTYPE = "Website Route Redirect"
MAX_ROUTE_LENGTH = 140
SAFE_ROUTE_SEGMENT = r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*"
PRODUCT_ROUTE_PATTERN = re.compile(rf"^{SAFE_ROUTE_SEGMENT}(?:/{SAFE_ROUTE_SEGMENT})*$")
DOCUMENT_FIELDS = ["name", "creation", "modified", "owner", "modified_by"]
WEBSITE_ITEM_FIELDS = [
	"name",
	"item_code",
	"variant_of",
	"web_item_name",
	"route",
	"slideshow",
	"website_image",
	"web_long_description",
]


def switch_off_webshop():
	installed_apps = frappe.get_installed_apps()
	if "webshop" not in installed_apps:
		return

	dependent_apps = [
		app
		for app in installed_apps
		if "webshop" in {parse_app_name(name) for name in frappe.get_hooks("required_apps", app_name=app)}
	]
	if dependent_apps:
		frappe.throw(
			_("Commera replaces webshop, but {0} still needs it on this site.").format(
				", ".join(dependent_apps)
			)
		)
	click.secho(
		"Commera replaces Webshop: switching Webshop off on this site. Its data stays, and the shop is offline "
		"until you publish your Commera store.",
		fg="yellow",
	)
	remove_from_installed_apps("webshop")


def release_payment_gateways_module():
	if frappe.db.get_value("Module Def", PAYMENTS_MODULE, "app_name") != "commera":
		return
	if frappe.db.exists("DocType", {"module": PAYMENTS_MODULE}):
		frappe.db.set_value("Module Def", PAYMENTS_MODULE, "app_name", "payments")
	else:
		frappe.db.delete("Module Def", PAYMENTS_MODULE)


def has_webshop_data() -> bool:
	return all(frappe.db.table_exists(doctype) for doctype in WEBSHOP_DOCTYPES)


def get_webshop_rows(doctype: str, fieldname: str, values, fields: list[str], **conditions) -> list[dict]:
	table = frappe.qb.DocType(doctype)
	rows = []
	for chunk in create_batch(list(dict.fromkeys(values)), IN_CLAUSE_CHUNK_SIZE):
		query = frappe.qb.from_(table).select(*[table[field] for field in fields])
		query = query.where(table[fieldname].isin(chunk))
		for condition_field, value in conditions.items():
			query = query.where(table[condition_field] == value)
		rows += query.run(as_dict=True)
	return rows


def insert_rows(doctype: str, fields: list[str], rows: list[tuple]):
	timestamp, user = now(), frappe.session.user
	frappe.db.bulk_insert(
		doctype,
		fields=[*DOCUMENT_FIELDS, *fields],
		values=[(frappe.generate_hash(length=10), timestamp, timestamp, user, user, *row) for row in rows],
	)


def get_webshop_published_items() -> set[str] | None:
	if not has_webshop_data():
		return None
	website_item = frappe.qb.DocType("Website Item")
	website_items = (
		frappe.qb.from_(website_item)
		.select(website_item.item_code, website_item.variant_of)
		.where(website_item.published == 1)
		.run(as_dict=True)
	)
	return {website_item.variant_of or website_item.item_code for website_item in website_items}


def get_webshop_store_defaults() -> dict:
	if not has_webshop_data():
		return {}
	return frappe.db.get_singles_dict("Webshop Settings")


def get_webshop_warehouse(company: str) -> str | None:
	if not has_webshop_data():
		return None
	website_item = frappe.qb.DocType("Website Item")
	warehouse = frappe.qb.DocType("Warehouse")
	rows = (
		frappe.qb.from_(website_item)
		.join(warehouse)
		.on(warehouse.name == website_item.website_warehouse)
		.select(website_item.website_warehouse)
		.where((website_item.published == 1) & (warehouse.company == company))
		.where((warehouse.is_group == 0) & (warehouse.disabled == 0))
		.groupby(website_item.website_warehouse)
		.orderby(Count(website_item.name), order=frappe.qb.desc)
		.limit(1)
		.run()
	)
	return rows[0][0] if rows else None


def apply_webshop_extras(item_codes: list[str], import_reviews: bool = True) -> dict:
	if not item_codes or not has_webshop_data():
		return {}

	products_by_template = get_rows(PRODUCT_DOCTYPE, "item_style", item_codes, ["name", "configurator"])
	if not products_by_template:
		return {}

	products_by_item, item_style_by_product = get_products_by_item(products_by_template)
	website_items = get_published_website_items(item_codes)

	set_product_names(website_items, products_by_template)
	add_extra_categories(website_items, products_by_template)
	set_product_images(website_items, products_by_template, products_by_item)
	set_product_routes(website_items, products_by_item)
	set_item_descriptions(website_items)
	return {
		"reviews": add_product_reviews(products_by_item, item_style_by_product) if import_reviews else 0,
		"wishlist_items": add_wishlist_items(products_by_item),
		"dropped_offers": count_dropped_offers(website_items),
	}


def get_products_by_item(products_by_template: dict) -> tuple[dict, dict]:
	products_by_item = {template: products[0].name for template, products in products_by_template.items()}
	item_style_by_product = {
		product.name: template for template, products in products_by_template.items() for product in products
	}
	size_rows = get_rows(
		"Color Size Item", "parent", item_style_by_product, ["item_code"], {"parenttype": PRODUCT_DOCTYPE}
	)
	for product, rows in size_rows.items():
		for row in rows:
			products_by_item.setdefault(row.item_code, product)
	return products_by_item, item_style_by_product


def get_published_website_items(item_codes: list[str]) -> list[dict]:
	website_items = {}
	for fieldname in ("item_code", "variant_of"):
		for row in get_webshop_rows("Website Item", fieldname, item_codes, WEBSITE_ITEM_FIELDS, published=1):
			website_items[row.name] = row
	template_codes = set(item_codes)
	return sorted(website_items.values(), key=lambda row: row.item_code not in template_codes)


def set_product_names(website_items: list[dict], products_by_template: dict):
	for website_item in website_items:
		if website_item.web_item_name and website_item.item_code in products_by_template:
			names = [product.name for product in products_by_template[website_item.item_code]]
			frappe.db.set_value(
				PRODUCT_DOCTYPE,
				{"name": ["in", names]},
				"display_name",
				website_item.web_item_name,
				update_modified=False,
			)


def add_extra_categories(website_items: list[dict], products_by_template: dict):
	category_rows = get_rows(
		"Website Item Group",
		"parent",
		[website_item.name for website_item in website_items],
		["item_group"],
		{"parenttype": "Website Item"},
	)
	products_by_item_group = {}
	for website_item in website_items:
		products = products_by_template.get(website_item.variant_of or website_item.item_code)
		for row in category_rows.get(website_item.name, []):
			if products and row.item_group:
				products_by_item_group.setdefault(row.item_group, []).append(products[0].configurator)
	add_collection_products(
		{add_category_collection(group): products for group, products in products_by_item_group.items()}
	)


def get_webshop_images(item_codes: list[str]) -> dict[str, str]:
	if not item_codes or not has_webshop_data():
		return {}
	website_items = get_published_website_items(item_codes)
	images_by_item = get_website_images(website_items)
	images = {}
	for website_item in website_items:
		if website_item.item_code in images_by_item:
			images.setdefault(
				website_item.variant_of or website_item.item_code, images_by_item[website_item.item_code][0]
			)
	return images


def set_product_images(
	website_items: list[dict], products_by_template: dict, products_by_item: dict[str, str]
):
	images_by_item = get_website_images(website_items)
	images_by_product = {}
	for website_item in website_items:
		images = images_by_item.get(website_item.item_code)
		product = products_by_item.get(website_item.item_code)
		if images and product and website_item.item_code not in products_by_template:
			images_by_product.setdefault(product, images)
	for product, template in get_products_without_own_photo(products_by_template).items():
		if template in images_by_item:
			images_by_product.setdefault(product, images_by_item[template])
	if not images_by_product:
		return

	image_row = frappe.qb.DocType("Website Slideshow Item")
	(
		frappe.qb.from_(image_row)
		.delete()
		.where(
			(image_row.parenttype == PRODUCT_DOCTYPE)
			& (image_row.parentfield == "images")
			& image_row.parent.isin(list(images_by_product))
		)
		.run()
	)
	insert_rows(
		"Website Slideshow Item",
		["parent", "parenttype", "parentfield", "idx", "image"],
		[
			(product, PRODUCT_DOCTYPE, "images", index, image)
			for product, images in images_by_product.items()
			for index, image in enumerate(images, start=1)
		],
	)


def get_website_images(website_items: list[dict]) -> dict[str, list[str]]:
	slideshow_images = get_rows(
		"Website Slideshow Item",
		"parent",
		[website_item.slideshow for website_item in website_items if website_item.slideshow],
		["image"],
		{"parenttype": "Website Slideshow", "image": ["is", "set"]},
	)
	images_by_item = {}
	for website_item in website_items:
		images = [row.image for row in slideshow_images.get(website_item.slideshow, [])]
		if images or website_item.website_image:
			images_by_item[website_item.item_code] = images or [website_item.website_image]
	return images_by_item


def get_products_without_own_photo(products_by_template: dict) -> dict[str, str]:
	template_images = get_rows("Item", "name", products_by_template, ["image"])
	product_images = get_rows(
		"Website Slideshow Item",
		"parent",
		[product.name for products in products_by_template.values() for product in products],
		["image"],
		{"parenttype": PRODUCT_DOCTYPE, "parentfield": "images"},
	)
	return {
		product.name: template
		for template, products in products_by_template.items()
		for product in products
		if {row.image for row in product_images.get(product.name, [])} <= {template_images[template][0].image}
	}


def get_product_route(website_item_route: str | None) -> str:
	route = (website_item_route or "").strip("/").removeprefix(PRODUCT_ROUTE_PREFIX)
	if not route or len(route) > MAX_ROUTE_LENGTH or not PRODUCT_ROUTE_PATTERN.fullmatch(route):
		return ""
	return route


def can_redirect_path(old_path: str) -> bool:
	if not old_path or not PRODUCT_ROUTE_PATTERN.fullmatch(old_path):
		return False
	first_segment = old_path.split("/", 1)[0].lower()
	if (
		first_segment in RESERVED_PATH_SEGMENTS
		or first_segment in STOREFRONT_SEGMENTS
		or first_segment.startswith("sitemap")
	):
		return False
	return is_page_path(f"/{old_path}") and not is_storefront_path(old_path)


def set_product_routes(website_items: list[dict], products_by_item: dict[str, str]):
	products_by_route = {}
	for website_item in website_items:
		product = products_by_item.get(website_item.item_code)
		route = get_product_route(website_item.route)
		if product and route and product not in products_by_route.values():
			products_by_route.setdefault(route, product)

	taken_routes = get_rows(PRODUCT_DOCTYPE, "route", products_by_route, ["name"])
	for route, product in products_by_route.items():
		if route not in taken_routes:
			frappe.db.set_value(PRODUCT_DOCTYPE, product, "route", route, update_modified=False)
	add_route_redirects(website_items, products_by_item)


def add_route_redirects(website_items: list[dict], products_by_item: dict[str, str]):
	product_rows = get_rows(PRODUCT_DOCTYPE, "name", products_by_item.values(), ["route"])
	redirects = {}
	for website_item in website_items:
		product = products_by_item.get(website_item.item_code)
		old_path = (website_item.route or "").strip("/ ")
		if not product or not can_redirect_path(old_path):
			continue
		new_path = PRODUCT_ROUTE_PREFIX + product_rows[product][0].route
		if old_path != new_path:
			redirects[old_path] = f"/{new_path}"
	add_redirects(redirects)


def add_category_redirects():
	if not has_webshop_data():
		return
	redirects = dict.fromkeys(LISTING_ROUTES, "/products")
	if frappe.db.has_column("Item Group", "route"):
		item_group = frappe.qb.DocType("Item Group")
		routes = dict(
			frappe.qb.from_(item_group)
			.select(item_group.name, item_group.route)
			.where((item_group.show_in_website == 1) & (item_group.route != ""))
			.run()
		)
		collections = get_rows(
			CATEGORY, "title", routes, ["route_slug"], {"enabled": 1, "route_slug": ["is", "set"]}
		)
		for name, (collection, *_others) in collections.items():
			old_path = routes[name].strip("/ ")
			if can_redirect_path(old_path):
				redirects[old_path] = f"/products?category={quote(collection.route_slug, safe='')}"
	add_redirects(redirects)


def add_redirects(target_by_path: dict[str, str]):
	redirects = {re.escape(path).replace("\\-", "-"): target for path, target in target_by_path.items()}
	existing_sources = frappe.get_all(
		REDIRECT_DOCTYPE, filters={"parent": "Website Settings"}, pluck="source"
	)
	new_sources = [source for source in redirects if source not in set(existing_sources)]
	if not new_sources:
		return

	insert_rows(
		REDIRECT_DOCTYPE,
		["parent", "parenttype", "parentfield", "idx", "source", "target", "redirect_http_status"],
		[
			(
				"Website Settings",
				"Website Settings",
				"route_redirects",
				index,
				source,
				redirects[source],
				"301",
			)
			for index, source in enumerate(new_sources, start=len(existing_sources) + 1)
		],
	)
	frappe.clear_document_cache("Website Settings")
	clear_website_cache()


def set_item_descriptions(website_items: list[dict]):
	long_descriptions = {
		website_item.item_code: website_item.web_long_description
		for website_item in website_items
		if strip_html(website_item.web_long_description or "").strip()
	}
	items = get_rows("Item", "name", long_descriptions, ["item_name", "description"])
	for item_code, (item,) in items.items():
		if strip_html(item.description or "").strip() in ("", item.item_name):
			frappe.db.set_value("Item", item_code, "description", long_descriptions[item_code])


def get_star_rating(rating) -> int:
	rating = flt(rating)
	stars = round(rating * 5) if rating <= 1 else round(rating)
	return min(5, max(1, stars))


def add_product_reviews(products_by_item: dict[str, str], item_style_by_product: dict[str, str]) -> int:
	reviews = get_webshop_rows(
		"Item Review",
		"item",
		products_by_item,
		["item", "user", "rating", "review_title", "comment", "creation", "modified"],
	)
	rows_by_name = {}
	for review in sorted(reviews, key=lambda row: row.creation, reverse=True):
		if not review.user or review.user == "Guest":
			continue
		product = products_by_item[review.item]
		name = get_review_name(product, review.user)
		rows_by_name.setdefault(
			name,
			(
				name,
				review.creation,
				review.modified,
				review.user,
				review.user,
				product,
				item_style_by_product[product],
				get_star_rating(review.rating),
				review.review_title,
				review.comment,
				1,
				0,
			),
		)
	existing_names = get_rows("Product Review", "name", rows_by_name, [])
	new_rows = [row for name, row in rows_by_name.items() if name not in existing_names]
	if not new_rows:
		return 0

	frappe.db.bulk_insert(
		"Product Review",
		fields=[
			*DOCUMENT_FIELDS,
			"variant",
			"item_style",
			"rating",
			"review_title",
			"comment",
			"is_published",
			"verified_purchase",
		],
		values=new_rows,
		ignore_duplicates=True,
	)
	for product in {row[5] for row in new_rows}:
		write_variant_rating(product)
	return len(new_rows)


def add_wishlist_items(products_by_item: dict[str, str]) -> int:
	wishlist_rows = get_webshop_rows(
		"Wishlist Item", "item_code", products_by_item, ["parent", "item_code"], parenttype="Wishlist"
	)
	pairs = {(row.parent, products_by_item[row.item_code]) for row in wishlist_rows}
	saved_rows = get_rows("Commera Wishlist Item", "user", {user for user, _product in pairs}, ["product"])
	existing_pairs = {(user, row.product) for user, rows in saved_rows.items() for row in rows}
	new_pairs = sorted(pairs - existing_pairs)
	if not new_pairs:
		return 0

	timestamp = now()
	frappe.db.bulk_insert(
		"Commera Wishlist Item",
		fields=[*DOCUMENT_FIELDS, "user", "product"],
		values=[
			(frappe.generate_hash(), timestamp, timestamp, user, user, user, product)
			for user, product in new_pairs
		],
		ignore_duplicates=True,
	)
	return len(new_pairs)


def count_dropped_offers(website_items: list[dict]) -> int:
	offers = get_webshop_rows(
		"Website Offer",
		"parent",
		[website_item.name for website_item in website_items],
		["name"],
		parenttype="Website Item",
	)
	return len(offers)
