import frappe
from frappe.query_builder import DocType

from commera.commera_ecommerce.doctype.commera_menu.menu_links import clear_menu_tree_cache
from commera.product_collections import CATEGORY, COLLECTION_PRODUCT, add_collection_products, get_route_slug
from commera.search.build import enqueue_full_rebuild


def execute():
	# The menu fields that told a collection from a menu entry left Commera Collection when it went flat.
	if not frappe.get_meta(CATEGORY).has_field("show_in_menu"):
		return

	category = DocType(CATEGORY)
	frappe.qb.update(category).set(category.route_slug, None).where(category.route_slug == "").run()
	for row in frappe.get_all(
		CATEGORY,
		filters={"route_slug": ("is", "not set")},
		fields=["name", "category_name", "parent_commera_collection", "show_in_menu", "item_group"],
		order_by="lft asc",
	):
		if not row.parent_commera_collection or not row.show_in_menu or row.item_group:
			slug = get_route_slug(frappe.scrub(row.category_name), row.name)
			frappe.db.set_value(CATEGORY, row.name, "route_slug", slug, update_modified=False)
	add_variant_item_groups()
	clear_menu_tree_cache()
	enqueue_full_rebuild(deduplicate=True)


def add_variant_item_groups():
	"""A colour page the Item Group Map filed apart from its product kept that listing. The storefront
	now lists products, so the product joins the collection mirroring that group."""
	variant = DocType("Style Attribute Variant")
	row = DocType(COLLECTION_PRODUCT)
	category = DocType(CATEGORY)
	pairs = (
		frappe.qb.from_(variant)
		.select(variant.configurator, variant.item_group)
		.distinct()
		.where(variant.configurator.isnotnull() & variant.item_group.isnotnull())
	).run()
	mirrors = dict(
		frappe.get_all(
			CATEGORY, filters={"item_group": ("is", "set")}, fields=["item_group", "name"], as_list=True
		)
	)
	filed = set(
		(
			frappe.qb.from_(row)
			.join(category)
			.on(category.name == row.parent)
			.select(row.product, category.item_group)
			.where((row.parenttype == CATEGORY) & category.item_group.isnotnull())
		).run()
	)
	products_by_category = {}
	for product, item_group in pairs:
		if (product, item_group) in filed:
			continue
		if collection := mirrors.get(item_group):
			products_by_category.setdefault(collection, []).append(product)
	add_collection_products(products_by_category)
