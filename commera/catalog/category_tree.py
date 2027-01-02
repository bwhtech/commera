from typing import NamedTuple

import frappe
from frappe import _
from frappe.model.naming import append_number_if_name_exists
from frappe.utils.nestedset import get_root_of

from commera.catalog.collection_products import STORE_COLLECTIONS, get_seeded_item_groups
from commera.catalog.product_taxonomy import (
	CATEGORY_PREFIX,
	TaxonomyCategory,
	get_match_rank,
	get_search_key,
	get_taxonomy,
	search_categories,
)

CHOICE_LIMIT = 50
PATH_SEPARATOR = " > "


class ItemGroupIndex(NamedTuple):
	groups_by_name: dict[str, frappe._dict]
	groups_by_path: dict[str, frappe._dict]
	children_by_path: dict[str, list[frappe._dict]]


def get_choices(search_text: str = "", parent: str = "") -> dict:
	index = get_item_group_index()
	if search_text:
		return {"category": None, "choices": search_choices(index, search_text)}
	category = get_node(index, parent) if parent else None
	return {"category": category, "choices": get_children(index, category["key"] if category else "")}


def get_item_group_index() -> ItemGroupIndex:
	rows = frappe.get_all(
		"Item Group", fields=["name", "parent_item_group", "custom_displayname", "is_group"]
	)
	rows_by_name = {row.name: row for row in rows}
	tree_tops = {get_root_of("Item Group"), STORE_COLLECTIONS}
	hidden = set(get_seeded_item_groups())

	def get_path(row) -> str:
		if row.path is None:
			label = row.custom_displayname or row.name
			parent = rows_by_name.get(row.parent_item_group)
			in_tree = parent and parent.name not in tree_tops
			row.path = f"{get_path(parent)}{PATH_SEPARATOR}{label}" if in_tree else label
		return row.path

	groups_by_name, groups_by_path, children_by_path = {}, {}, {}
	for row in rows:
		if row.name in tree_tops:
			continue
		row.label = row.custom_displayname or row.name
		row.key = get_path(row).casefold()
		row.hidden = row.name in hidden
		groups_by_name[row.name] = row
		groups_by_path.setdefault(row.key, row)
	for row in groups_by_path.values():
		if not row.hidden:
			children_by_path.setdefault(get_parent_key(row.key), []).append(row)
	return ItemGroupIndex(groups_by_name, groups_by_path, children_by_path)


def get_item_group_category(item_group: str) -> TaxonomyCategory | None:
	group = get_item_group_index().groups_by_name.get(item_group)
	return get_taxonomy().categories_by_path.get(group.key) if group else None


def get_parent_key(key: str) -> str:
	return key.rpartition(PATH_SEPARATOR)[0]


def get_parent_name(path: str) -> str:
	return path.rpartition(PATH_SEPARATOR)[0].rpartition(PATH_SEPARATOR)[2]


def get_children(index: ItemGroupIndex, key: str) -> list[dict]:
	taxonomy = get_taxonomy()
	taxonomy_parent = taxonomy.categories_by_path.get(key) if key else None
	choices = {}
	if taxonomy_parent or not key:
		for category in taxonomy.children.get(taxonomy_parent.id if taxonomy_parent else "", []):
			choices[category.path.casefold()] = get_taxonomy_choice(index, category)
	for group in index.children_by_path.get(key, []):
		choices[group.key] = get_group_choice(index, group)
	return sorted(choices.values(), key=lambda choice: choice["name"].casefold())


def search_choices(index: ItemGroupIndex, search_text: str) -> list[dict]:
	query_key = get_search_key(search_text)
	terms = [key for key in (get_search_key(word) for word in search_text.split()) if key]
	if not terms:
		return []
	matches = sorted(
		(get_match_rank(get_search_key(group.label), query_key), len(group.label), group.key, group)
		for group in index.groups_by_path.values()
		if not group.hidden and all(term in get_search_key(group.path) for term in terms)
	)
	choices = {group.key: get_group_choice(index, group) for *_rank, group in matches[:CHOICE_LIMIT]}
	taxonomy = get_taxonomy()
	for summary in search_categories(search_text, CHOICE_LIMIT):
		category = taxonomy.categories[summary["id"]]
		choices.setdefault(category.path.casefold(), get_taxonomy_choice(index, category))
	return list(choices.values())[:CHOICE_LIMIT]


def get_group_choice(index: ItemGroupIndex, group: frappe._dict) -> dict:
	taxonomy_category = get_taxonomy().categories_by_path.get(group.key)
	return {
		"value": group.name,
		"name": group.label,
		"parent": get_parent_name(group.path),
		"has_children": bool(
			index.children_by_path.get(group.key)
			or (taxonomy_category and get_taxonomy().children.get(taxonomy_category.id))
		),
	}


def get_taxonomy_choice(index: ItemGroupIndex, category: TaxonomyCategory) -> dict:
	key = category.path.casefold()
	if group := index.groups_by_path.get(key):
		return get_group_choice(index, group)
	return {
		"value": f"{CATEGORY_PREFIX}{category.id}",
		"name": category.name,
		"parent": get_parent_name(category.path),
		"has_children": bool(get_taxonomy().children.get(category.id) or index.children_by_path.get(key)),
	}


def get_node(index: ItemGroupIndex, value: str) -> dict | None:
	if value.startswith(CATEGORY_PREFIX):
		category = get_taxonomy().categories.get(value.removeprefix(CATEGORY_PREFIX))
		if not category:
			return None
		key, choice = category.path.casefold(), get_taxonomy_choice(index, category)
	else:
		group = index.groups_by_name.get(value)
		if not group:
			return None
		key, choice = group.key, get_group_choice(index, group)
	return {**choice, "key": key, "parent_value": get_value_at(index, get_parent_key(key))}


def get_value_at(index: ItemGroupIndex, key: str) -> str:
	if not key:
		return ""
	if group := index.groups_by_path.get(key):
		return group.name
	category = get_taxonomy().categories_by_path.get(key)
	return f"{CATEGORY_PREFIX}{category.id}" if category else ""


def add_taxonomy_item_groups(category_id: str) -> str:
	taxonomy = get_taxonomy()
	category = taxonomy.categories.get(category_id)
	if not category:
		frappe.throw(_("Category {0} does not exist.").format(category_id))
	lineage = []
	while category:
		lineage.insert(0, category)
		category = taxonomy.categories.get(category.parent)

	index = get_item_group_index()
	parent = get_root_of("Item Group")
	parent_label = parent
	for level in lineage:
		is_leaf = level is lineage[-1]
		group = index.groups_by_path.get(level.path.casefold())
		if group and not is_leaf and not group.is_group:
			frappe.db.set_value("Item Group", group.name, "is_group", 1)
		parent = (
			group.name
			if group
			else add_item_group(
				level.name, parent, parent_label, is_group=not is_leaf, hsn_code=get_category_hsn(level)
			)
		)
		parent_label = level.name
	return parent


def add_item_group(
	label: str, parent: str, parent_label: str, is_group: bool, hsn_code: str | None = None
) -> str:
	group = frappe.new_doc("Item Group")
	group.item_group_name = get_free_item_group_name(label, parent_label)
	group.custom_displayname = label
	group.parent_item_group = parent
	group.is_group = int(is_group)
	if hsn_code:
		group.gst_hsn_code = hsn_code
	group.insert()
	return group.name


def get_category_hsn(category: TaxonomyCategory) -> str | None:
	if not category.hsn_code or not frappe.get_meta("Item Group").has_field("gst_hsn_code"):
		return None
	return category.hsn_code if frappe.db.exists("GST HSN Code", category.hsn_code) else None


def get_free_item_group_name(label: str, parent_label: str) -> str:
	if not frappe.db.exists("Item Group", label) and not frappe.db.exists("Item", label):
		return label
	return append_number_if_name_exists("Item Group", f"{label} ({parent_label})")


def set_item_group_displayname(doc, method):
	# ERPNext's setup wizard and its fixtures insert Item Groups without knowing about commera's
	# shopper-facing name, so fall back to the group name instead of refusing the insert.
	if not doc.get("custom_displayname"):
		doc.custom_displayname = doc.item_group_name or doc.name
