# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""What a menu entry links to, and the storefront href it resolves to."""

from urllib.parse import quote

import frappe

from commera.commera_ecommerce.doctype.commera_settings.editor_input import require_safe_url
from commera.localization import url
from commera.utils import IN_CLAUSE_CHUNK_SIZE

ITEM_GROUP_LINK_DOCTYPE = "Commera Collection Item Group"
# Entries whose target can vanish (deleted, disabled, unpublished); the storefront drops them then.
TARGET_LINK_TYPES = ("Collection", "Product", "Page")


def clear_unused_link_targets(doc):
	"""Keep only the target the link type uses. Jinja autoescaping is off, so a `javascript:` URL is
	stored XSS, and the model is the only place covering the Desk, REST and fixture write paths."""
	if doc.link_type != "Item Group":
		doc.link_item_groups = []
	if doc.link_type != "Brand":
		doc.link_brand = None
	if doc.link_type != "Collection":
		doc.link_collection = None
	if doc.link_type != "Product":
		doc.link_product = None
	if doc.link_type != "Page":
		doc.link_page = None
	if doc.link_type != "URL":
		doc.link_url = None
		return

	doc.link_url = require_safe_url(doc.link_url, frappe._("URL is required."))


def clear_menu_tree_cache(*_args, **_kwargs):
	from commera.storefront_cache import bump_catalog_and_shop

	if hasattr(frappe.local, "commera_storefront_menu"):
		delattr(frappe.local, "commera_storefront_menu")
	bump_catalog_and_shop()


def get_item_groups_by_entry(entry_names, parenttype="Commera Menu"):
	"""Item groups each menu entry links, keyed by entry and in the order the editor stored them."""
	item_groups_by_entry = {}
	for offset in range(0, len(entry_names), IN_CLAUSE_CHUNK_SIZE):
		rows = frappe.get_all(
			ITEM_GROUP_LINK_DOCTYPE,
			filters={
				"parenttype": parenttype,
				"parent": ["in", entry_names[offset : offset + IN_CLAUSE_CHUNK_SIZE]],
			},
			fields=["parent", "item_group"],
			order_by="parent asc, idx asc",
		)
		for row in rows:
			item_groups_by_entry.setdefault(row.parent, []).append(row.item_group)
	return item_groups_by_entry


def add_link_targets(entries):
	collections = get_linked_collections(link_targets(entries, "Collection", "link_collection"))
	products = get_linked_products(link_targets(entries, "Product", "link_product"))
	pages = get_linked_pages(link_targets(entries, "Page", "link_page"))

	for entry in entries:
		if entry.link_type == "Collection" and entry.link_collection in collections:
			collection = collections[entry.link_collection]
			entry.link_label = collection.title
			entry.link_route = collection.route_slug
			entry.link_resolved = collection.enabled
		elif entry.link_type == "Product" and entry.link_product in products:
			product = products[entry.link_product]
			entry.link_label = product.label
			entry.link_route = product.route
			entry.link_resolved = bool(product.route)
		elif entry.link_type == "Page" and entry.link_page in pages:
			page = pages[entry.link_page]
			entry.link_label = page.name
			entry.link_route = page.route
			entry.link_resolved = bool(page.published and page.route)


def link_targets(entries, link_type, fieldname):
	return list({entry[fieldname] for entry in entries if entry.link_type == link_type and entry[fieldname]})


def get_linked_collections(names):
	if not names:
		return {}

	return {
		row.name: row
		for row in frappe.get_all(
			"Commera Collection",
			filters={"name": ["in", names]},
			fields=["name", "title", "route_slug", "enabled"],
		)
	}


def get_linked_products(names):
	if not names:
		return {}

	configurator = frappe.qb.DocType("Style Attribute Configurator")
	item = frappe.qb.DocType("Item")
	products = {
		row.name: frappe._dict(label=row.item_name or row.name, route=None)
		for row in frappe.qb.from_(configurator)
		.left_join(item)
		.on(item.name == configurator.item_template)
		.select(configurator.name, item.item_name)
		.where(configurator.name.isin(names))
		.run(as_dict=True)
	}

	for variant in frappe.get_all(
		"Style Attribute Variant",
		filters={"configurator": ["in", list(products)], "is_published": 1, "route": ["is", "set"]},
		fields=["configurator", "route"],
		order_by="idx asc, attribute_value asc",
	):
		if not products[variant.configurator].route:
			products[variant.configurator].route = variant.route
	return products


def get_linked_pages(names):
	if not names:
		return {}

	return {
		page.name: page
		for page in frappe.get_all(
			"Shop Web Page", filters={"name": ["in", names]}, fields=["name", "route", "published"]
		)
	}


def drop_dead_links(nodes):
	kept = [node for node in nodes if node["href"] or node["link_type"] not in TARGET_LINK_TYPES]
	for node in kept:
		node["children"] = drop_dead_links(node["children"])
	return kept


def set_hrefs(node, root_slug):
	node["href"] = get_node_href(node, root_slug)
	for child in node["children"]:
		set_hrefs(child, root_slug)


def get_listing_href(root_slug, handles):
	"""Product listing URL for a menu entry's collections, as the `?subcategory=` filter expects."""
	subcategory = quote(",".join(handles))
	if root_slug:
		return url(f"/products?category={root_slug}&subcategory={subcategory}")
	return url(f"/products?subcategory={subcategory}")


def get_node_href(node, root_slug):
	from commera.product_collections import get_subcategory_handles

	if node["link_type"] == "URL":
		return url(node["url"]) or None
	if node["link_type"] == "Brand":
		return url(f"/products?brands={quote(node['brand'])}") if node["brand"] else None
	if node["link_type"] == "Item Group" and node["item_groups"]:
		return get_listing_href(root_slug, get_subcategory_handles(node["item_groups"]))
	if node["link_type"] in TARGET_LINK_TYPES and not node["link_resolved"]:
		return None
	if node["link_type"] == "Collection":
		return url(f"/products?category={quote(node['link_route'])}") if node["link_route"] else None
	if node["link_type"] == "Product":
		return url(f"/products/{quote(node['link_route'])}")
	if node["link_type"] == "Page":
		return url(f"/page/{quote(node['link_route'])}")
	if not node["parent"]:
		return url(f"/products?category={root_slug}")
	return None
