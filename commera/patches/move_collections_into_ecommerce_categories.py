import frappe
from frappe.query_builder import DocType
from frappe.utils import create_batch

from commera.commera_ecommerce.doctype.commera_menu.menu_links import (
	ITEM_GROUP_LINK_DOCTYPE,
	clear_menu_tree_cache,
	get_item_groups_by_entry,
)
from commera.product_collections import (
	CATEGORY,
	COLLECTIONS_FIELD,
	PRODUCT_COLLECTION,
	STORE_COLLECTIONS,
	add_category_collection,
	add_collection_products,
	get_product_collections,
)
from commera.utils import IN_CLAUSE_CHUNK_SIZE


def execute():
	"""Give each Item Group collection its Commera Collection, as saving the product does. It runs
	after the menu patches, so the new collections stay out of the copied menu."""
	legacy_by_group, linked_collections = get_legacy_collection_links()
	collections = {
		group: legacy_by_group.get(group) or add_category_collection(group, exclude=linked_collections)
		for group in get_collection_item_groups()
	}
	add_collection_products(get_products_by_collection(collections))
	clear_menu_tree_cache()


def get_legacy_collection_links():
	fields = ["name", "route_slug"]
	if frappe.db.has_column(CATEGORY, "item_group"):
		fields.append("item_group")
	rows = frappe.get_all(CATEGORY, fields=fields, order_by="creation asc, name asc")
	child_links = (
		get_item_groups_by_entry([row.name for row in rows], CATEGORY)
		if frappe.db.table_exists(ITEM_GROUP_LINK_DOCTYPE)
		else {}
	)
	by_group = {}
	linked_collections = set()
	for row in rows:
		groups = [row.item_group] if row.get("item_group") else child_links.get(row.name, [])
		if groups:
			linked_collections.add(row.name)
		if row.route_slug:
			for group in groups:
				by_group.setdefault(group, row.name)
	return by_group, linked_collections


def get_collection_item_groups() -> list[str]:
	item_group = DocType("Item Group")
	item_groups = []
	if store := frappe.db.get_value("Item Group", STORE_COLLECTIONS, ["lft", "rgt"], as_dict=True):
		item_groups += (
			frappe.qb.from_(item_group)
			.select(item_group.name)
			.where((item_group.lft > store.lft) & (item_group.rgt < store.rgt))
			.where(item_group.rgt == item_group.lft + 1)
			.orderby(item_group.lft)
		).run(pluck=True)

	item_groups += frappe.get_all(
		PRODUCT_COLLECTION,
		filters={"parenttype": "Item", "parentfield": COLLECTIONS_FIELD},
		pluck="item_group",
		distinct=True,
	)
	item = DocType("Item")
	configurator = DocType("Style Attribute Configurator")
	item_groups += (
		frappe.qb.from_(item)
		.join(configurator)
		.on(configurator.item_template == item.name)
		.select(item.item_group)
		.distinct()
	).run(pluck=True)
	return list(dict.fromkeys(group for group in item_groups if group))


def get_products_by_collection(collections) -> dict[str, list[str]]:
	configurators = frappe.get_all(
		"Style Attribute Configurator", fields=["name", "item_template"], order_by="creation asc"
	)
	templates = [configurator.item_template for configurator in configurators]
	product_collections = get_product_collections(templates)
	item_group_by_template = {}
	for chunk in create_batch(templates, IN_CLAUSE_CHUNK_SIZE):
		item_group_by_template.update(
			frappe.get_all(
				"Item", filters={"name": ["in", chunk]}, fields=["name", "item_group"], as_list=True
			)
		)

	products_by_collection = {}
	for configurator in configurators:
		template = configurator.item_template
		for item_group in product_collections.get(template) or [item_group_by_template.get(template)]:
			if collection := collections.get(item_group):
				products_by_collection.setdefault(collection, []).append(configurator.name)
	return products_by_collection
