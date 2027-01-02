# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.query_builder import Case, Order
from frappe.query_builder.functions import Count
from frappe.utils.data import cint, cstr
from frappe.utils.nestedset import get_root_of
from pypika.analytics import Count as WindowCount
from pypika.terms import ExistsCriterion, PseudoColumn, Star

from commera.catalog.collection_products import (
	CATEGORY,
	COLLECTION_PRODUCT,
	STORE_COLLECTIONS,
	add_category_collection,
	add_collection_products,
	add_store_collections_parent,
	get_collections_by_product,
	get_product_configurators,
	get_seeded_item_groups,
	is_product,
	refresh_storefront_products,
	remove_collection_products,
	save_legacy_collections,
)
from commera.catalog.images import get_product_covers
from commera.catalog.variants import get_variant_names
from commera.commera.doctype.commera_menu.menu_links import clear_menu_tree_cache
from commera.platform.list_query import get_condition_values
from commera.search.sync import enqueue_upsert
from commera.taxes.service import is_hsn_shown

PAGE_LENGTH = 20
BULK_PRODUCT_LIMIT = 100
COLLECTION_PAGE_LENGTH = 10

# The Collections list's sortable columns; the name breaks ties so pages never overlap.
COLLECTION_SORTS = {
	"title": lambda row: (cstr(row["title"]).casefold(), row["name"]),
	"count": lambda row: (row["count"], row["name"]),
}
COLLECTION_OPERATORS = ("=", "!=", "in", "not in", "is")


def read_categories(search_text: str | None = None) -> list:
	item_group = frappe.qb.DocType("Item Group")
	query = (
		get_store_collections_query(item_group, search_text)
		.select(item_group.name)
		.orderby(item_group.name)
		.limit(100)
	)
	return query.run(pluck=True)


def read_default_category() -> str | None:
	item_group = frappe.qb.DocType("Item Group")
	item = frappe.qb.DocType("Item")
	sac = frappe.qb.DocType("Style Attribute Configurator")

	last_used = (
		get_store_collections_query(item_group)
		.join(item)
		.on(item.item_group == item_group.name)
		.join(sac)
		.on(sac.item_template == item.name)
		.select(item.item_group)
		.orderby(item.creation, order=Order.desc)
		.limit(1)
	).run(pluck=True)
	if last_used:
		return last_used[0]

	newest = (
		get_store_collections_query(item_group)
		.select(item_group.name)
		.orderby(item_group.creation, order=Order.desc)
		.limit(1)
	).run(pluck=True)
	return newest[0] if newest else None


def save_category(title: str, top_level: bool = False, gst_hsn_code: str | None = None) -> dict:
	title = cstr(title).strip()
	if not title:
		frappe.throw(_("Enter a category name"))
	if frappe.db.exists("Item Group", title):
		frappe.throw(_("A category with this name already exists."), frappe.DuplicateEntryError)
	gst_hsn_code = cstr(gst_hsn_code).strip()
	if top_level and not gst_hsn_code and is_hsn_shown():
		frappe.throw(_("Choose an HSN / SAC code for this category."))
	category = frappe.new_doc("Item Group")
	category.item_group_name = title
	category.parent_item_group = get_root_of("Item Group") if top_level else add_store_collections_parent()
	category.custom_displayname = title
	if top_level and gst_hsn_code:
		category.gst_hsn_code = gst_hsn_code
	category.insert()
	return {"name": category.name}


def read_collections(search_text: str | None = None, limit: int | None = 100) -> list:
	filters = {}
	needle = cstr(search_text).strip()
	if needle:
		filters["title"] = ["like", f"%{needle}%"]
	return frappe.get_all(
		CATEGORY,
		filters=filters,
		fields=["name as value", "title as label"],
		order_by="title asc, name asc",
		limit=limit,
	)


def read_collection_list(
	search: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	sort_by: str = "title",
	sort_order: str = "asc",
) -> dict:
	if sort_by not in COLLECTION_SORTS:
		frappe.throw(_("Cannot sort by {0}.").format(sort_by))
	start = cint(start)
	page_length = cint(page_length) or PAGE_LENGTH

	options = read_collections(search, limit=None)
	# Counting every match first lets a sort on count run across pages, not within one.
	counts = get_collection_product_counts([option["value"] for option in options])
	rows = [
		{"name": option["value"], "title": option["label"], "count": counts.get(option["value"], 0)}
		for option in options
	]
	if sort_by != "title" or sort_order == "desc":
		rows.sort(key=COLLECTION_SORTS[sort_by], reverse=sort_order == "desc")
	return {"collections": rows[start : start + page_length], "total": len(rows)}


def read_collection_detail(
	collection: str, search: str | None = None, start: int = 0, page_length: int = COLLECTION_PAGE_LENGTH
) -> dict:
	collection = get_collection(collection)
	item = frappe.qb.DocType("Item")
	in_collection = get_collection_criterion(collection)
	query = frappe.qb.from_(item).where(is_product(item))
	if search:
		query = query.where(item.item_name.like(f"%{search}%"))
	rows = (
		query.where((item.disabled == 0) | in_collection)
		.select(
			item.name,
			item.item_name,
			item.image,
			item.item_group,
			item.disabled,
			Case().when(in_collection, 1).else_(0).as_("in_collection"),
			WindowCount(Star()).over().as_("total_count"),
		)
		.orderby(PseudoColumn("in_collection"), order=Order.desc)
		.orderby(item.item_name)
		.orderby(item.name)
		.limit(min(cint(page_length) or COLLECTION_PAGE_LENGTH, BULK_PRODUCT_LIMIT * 5))
		.offset(cint(start))
	).run(as_dict=True)
	covers = get_product_covers([row.name for row in rows if not row.image])
	return {
		"name": collection,
		"title": frappe.db.get_value(CATEGORY, collection, "title"),
		"count": len(get_collection_templates(collection)),
		"total": cint(rows[0].total_count) if rows else 0,
		"products": [
			{
				"name": row.name,
				"title": row.item_name,
				"image": row.image or covers.get(row.name),
				"category": row.item_group,
				"disabled": bool(row.disabled),
				"in_collection": bool(row.in_collection),
			}
			for row in rows
		],
	}


def save_collection(title: str) -> dict:
	frappe.has_permission(CATEGORY, ptype="create", throw=True)

	title = get_collection_title(title)
	collection = frappe.new_doc(CATEGORY)
	collection.title = title
	collection.enabled = 1
	collection.insert()
	return {"name": collection.name, "title": title}


def rename_collection_record(collection: str, title: str) -> dict:
	collection = get_collection(collection)
	frappe.has_permission(CATEGORY, doc=collection, ptype="write", throw=True)
	title = get_collection_title(title, collection)
	frappe.db.set_value(CATEGORY, collection, "title", title)
	# set_value skips the doc events: refresh the menu, cached pages, and the search index here.
	frappe.clear_document_cache(CATEGORY, collection)
	clear_menu_tree_cache()
	enqueue_upsert(CATEGORY, collection)
	return {"name": collection, "title": title}


def delete_collection_record(collection: str) -> None:
	collection = get_collection(collection)
	templates = get_collection_templates(collection)
	frappe.delete_doc(CATEGORY, collection)
	if templates:
		save_legacy_collections(templates)


def add_collection_members(item_templates: list | str, collection: str) -> dict:
	collection = get_collection(collection)
	configurators = get_writable_configurators(item_templates)
	present = set(get_collection_templates(collection))
	add_collection_products({collection: list(configurators.values())})
	save_legacy_collections(list(configurators))
	return {
		"updated": [name for name in configurators if name not in present],
		"collection": frappe.db.get_value(CATEGORY, collection, "title"),
	}


def remove_collection_members(item_templates: list | str, collection: str) -> dict:
	collection = get_collection(collection)
	configurators = get_writable_configurators(item_templates)
	present = set(get_collection_templates(collection))
	row = frappe.qb.DocType(COLLECTION_PRODUCT)
	(
		frappe.qb.from_(row)
		.delete()
		.where((row.parenttype == CATEGORY) & (row.parent == collection))
		.where(row.product.isin(list(configurators.values())))
	).run()
	if configurators:
		refresh_storefront_products(configurators.values())
	save_legacy_collections(list(configurators))
	return {
		"updated": [name for name in configurators if name in present],
		"collection": frappe.db.get_value(CATEGORY, collection, "title"),
	}


def save_product_collections(item_template: str, collections: list) -> None:
	configurator = get_product_configurators([item_template]).get(item_template)
	if not configurator:
		return
	current = get_collections_by_product([configurator]).get(configurator, [])
	if stale := [name for name in current if name not in collections]:
		remove_collection_products(configurator, stale)
	add_collection_products({name: [configurator] for name in collections if name not in current})
	save_legacy_collections([item_template])


def clear_variant_item_group(variant_name: str) -> None:
	variant = frappe.get_doc("Style Attribute Variant", variant_name)
	variant.item_group = None
	variant.save()


def save_variant_collections(item_templates: list) -> None:
	# ponytail: one save per option so update_item_group and the search sync hooks run; move to
	# a background job if a store ever files more options at once than a request can carry.
	for variant_name in get_variant_names(item_templates):
		clear_variant_item_group(variant_name)


def add_to_category_collection(item_template: str, item_group: str) -> None:
	configurator = get_product_configurators([item_template]).get(item_template)
	if not configurator:
		return
	add_collection_products({add_category_collection(item_group): [configurator]})
	save_legacy_collections([item_template])


def get_store_collections_query(item_group, search: str | None = None):
	"""Leaf Item Groups under Store Collections, plus any a product is filed under outside it.
	ERPNext's preset groups stay out, as add_to_store_collections leaves them where they are."""
	store_collections = frappe.qb.DocType("Item Group").as_("store_collections")
	item = frappe.qb.DocType("Item")
	filed = frappe.qb.from_(item).select(item.item_group).where(is_product(item))
	under_store_collections = (item_group.lft > store_collections.lft) & (
		item_group.rgt < store_collections.rgt
	)
	filed_outside = item_group.name.isin(filed) & item_group.name.notin(get_seeded_item_groups())
	query = (
		frappe.qb.from_(item_group)
		.left_join(store_collections)
		.on(store_collections.name == STORE_COLLECTIONS)
		.where(item_group.rgt == item_group.lft + 1)
		.where(under_store_collections | filed_outside)
	)
	if search:
		query = query.where(item_group.name.like(f"%{cstr(search)}%"))
	return query


def get_collection_criterion(collection):
	sac = frappe.qb.DocType("Style Attribute Configurator")
	item = frappe.qb.DocType("Item")
	row = frappe.qb.DocType(COLLECTION_PRODUCT)
	return ExistsCriterion(
		frappe.qb.from_(row)
		.join(sac)
		.on(sac.name == row.product)
		.select(1)
		.where((sac.item_template == item.name) & (row.parenttype == CATEGORY) & (row.parent == collection))
	)


def get_collection(collection: str) -> str:
	name = frappe.db.get_value(CATEGORY, cstr(collection).strip(), "name")
	if not name:
		frappe.throw(_("Collection {0} does not exist.").format(collection))
	return name


def parse_collections(collections: list | str | None) -> list:
	collections = frappe.parse_json(collections) if isinstance(collections, str) else collections
	if collections is None:
		return []
	if not isinstance(collections, list):
		frappe.throw(_("Collections could not be read."))
	names = list(dict.fromkeys(cstr(name).strip() for name in collections if cstr(name).strip()))
	if not names:
		return []
	found = set(frappe.get_all(CATEGORY, filters={"name": ["in", names]}, pluck="name"))
	for name in names:
		if name not in found:
			frappe.throw(_("Collection {0} does not exist.").format(name))
	return names


def parse_item_templates(item_templates: list | str) -> list:
	item_templates = frappe.parse_json(item_templates)
	if not isinstance(item_templates, list) or not item_templates:
		frappe.throw(_("Select at least one product."))
	if len(item_templates) > BULK_PRODUCT_LIMIT:
		frappe.throw(_("Change at most {0} products at a time.").format(BULK_PRODUCT_LIMIT))
	return list(dict.fromkeys(cstr(name) for name in item_templates))


def get_collection_templates(collection: str) -> list:
	row = frappe.qb.DocType(COLLECTION_PRODUCT)
	sac = frappe.qb.DocType("Style Attribute Configurator")
	return (
		frappe.qb.from_(row)
		.join(sac)
		.on(sac.name == row.product)
		.select(sac.item_template)
		.where((row.parenttype == CATEGORY) & (row.parent == collection))
		.orderby(row.idx)
	).run(pluck=True)


def product_names(item_templates, collection: str | None = None) -> list:
	"""The given products, narrowed to those in `collection` when one is given."""
	item_templates = set(item_templates)
	if collection:
		item_templates &= set(get_collection_templates(collection))
	return list(item_templates)


def get_templates_in_collections(collections: list | None = None) -> list:
	"""The products filed under any of `collections`, or under any collection at all when None."""
	row = frappe.qb.DocType(COLLECTION_PRODUCT)
	sac = frappe.qb.DocType("Style Attribute Configurator")
	query = (
		frappe.qb.from_(row)
		.join(sac)
		.on(sac.name == row.product)
		.select(sac.item_template)
		.distinct()
		.where(row.parenttype == CATEGORY)
	)
	if collections is not None:
		query = query.where(row.parent.isin(collections or [""]))
	return query.run(pluck=True)


def build_collection_condition(template_term, operator_name: str, value):
	"""One Filter control row on collection, as a criterion on the column holding the product."""
	if operator_name not in COLLECTION_OPERATORS:
		frappe.throw(_("Cannot filter by collection with {0}.").format(operator_name))
	if operator_name == "is":
		templates, inside = get_templates_in_collections(), value == "set"
	else:
		wanted = [value] if operator_name in ("=", "!=") else get_condition_values(value)
		templates, inside = get_templates_in_collections(wanted), operator_name in ("=", "in")
	templates = templates or [""]
	return template_term.isin(templates) if inside else template_term.notin(templates)


def get_template_collections(item_templates) -> dict[str, list[str]]:
	configurators = get_product_configurators(item_templates)
	collections_by_product = get_collections_by_product(configurators.values())
	return {
		template: collections_by_product.get(configurator, [])
		for template, configurator in configurators.items()
	}


def get_collection_titles(collections) -> dict[str, str]:
	if not collections:
		return {}
	return dict(
		frappe.get_all(
			CATEGORY,
			filters={"name": ["in", list(collections)]},
			fields=["name", "title"],
			as_list=True,
		)
	)


def get_collection_product_counts(collection_names) -> dict:
	"""How many products sit in each collection, in one grouped query regardless of how many collections."""
	if not collection_names:
		return {}

	row = frappe.qb.DocType(COLLECTION_PRODUCT)
	rows = (
		frappe.qb.from_(row)
		.select(row.parent, Count(row.product).distinct().as_("count"))
		.where((row.parenttype == CATEGORY) & row.parent.isin(collection_names))
		.groupby(row.parent)
	).run(as_dict=True)

	return {row.parent: row.count for row in rows}


def get_collection_title(title: str, collection: str | None = None) -> str:
	title = cstr(title).strip()
	if not title:
		frappe.throw(_("Enter a collection name"))
	taken = frappe.get_all(CATEGORY, filters={"title": title, "name": ["!=", collection or ""]}, limit=1)
	if taken:
		frappe.throw(_("A collection with this name already exists."), frappe.DuplicateEntryError)
	return title


def get_writable_configurators(item_templates: list | str) -> dict[str, str]:
	frappe.has_permission("Item", ptype="write", throw=True)
	frappe.has_permission(CATEGORY, ptype="write", throw=True)
	item_templates = parse_item_templates(item_templates)
	for item_template in item_templates:
		frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)
	return get_product_configurators(item_templates)
