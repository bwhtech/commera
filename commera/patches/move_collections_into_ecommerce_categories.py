import frappe
from frappe.query_builder import DocType
from frappe.utils import create_batch

from commera.commera_ecommerce.doctype.commera_menu.menu_links import (
	ITEM_GROUP_LINK_DOCTYPE,
	clear_menu_tree_cache,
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
	# The flat DocType drops this field before post_model_sync runs, so only the table still has it.
	if not frappe.db.has_column(CATEGORY, "item_group"):
		return

	convert_single_group_menu_entries()
	for item_group in get_collection_item_groups():
		add_category_collection(item_group)
	add_collection_products(get_products_by_category())
	clear_menu_tree_cache()


def convert_single_group_menu_entries():
	link = DocType(ITEM_GROUP_LINK_DOCTYPE)
	rows = (
		frappe.qb.from_(link)
		.select(link.parent, link.item_group)
		.where(link.parenttype == CATEGORY)
		.orderby(link.parent)
		.orderby(link.idx)
	).run(as_dict=True)
	groups_by_entry = {}
	entries_by_group = {}
	for row in rows:
		groups_by_entry.setdefault(row.parent, []).append(row.item_group)
		entries_by_group.setdefault(row.item_group, set()).add(row.parent)

	candidates = set(
		frappe.get_all(
			CATEGORY,
			filters={"link_type": "Item Group", "item_group": ["is", "not set"]},
			pluck="name",
		)
	)
	mirrored = set(frappe.get_all(CATEGORY, filters={"item_group": ["is", "set"]}, pluck="item_group"))
	for entry, item_groups in groups_by_entry.items():
		if entry not in candidates or len(item_groups) != 1:
			continue
		item_group = item_groups[0]
		if len(entries_by_group[item_group]) > 1 or item_group in mirrored:
			continue
		frappe.db.set_value(CATEGORY, entry, "item_group", item_group, update_modified=False)
		mirrored.add(item_group)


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


def get_products_by_category() -> dict[str, list[str]]:
	configurators = frappe.get_all(
		"Style Attribute Configurator", fields=["name", "item_template"], order_by="creation asc"
	)
	templates = [configurator.item_template for configurator in configurators]
	collections = get_product_collections(templates)
	item_group_by_template = {}
	for chunk in create_batch(templates, IN_CLAUSE_CHUNK_SIZE):
		item_group_by_template.update(
			frappe.get_all(
				"Item", filters={"name": ["in", chunk]}, fields=["name", "item_group"], as_list=True
			)
		)
	category_by_item_group = dict(
		frappe.get_all(
			CATEGORY, filters={"item_group": ["is", "set"]}, fields=["item_group", "name"], as_list=True
		)
	)

	products_by_category = {}
	for configurator in configurators:
		template = configurator.item_template
		for item_group in collections.get(template) or [item_group_by_template.get(template)]:
			if category := category_by_item_group.get(item_group):
				products_by_category.setdefault(category, []).append(configurator.name)
	return products_by_category
