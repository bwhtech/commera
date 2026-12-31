import frappe

from commera.catalog.option_rules import get_product_name
from commera.search.build import enqueue_full_rebuild

PRODUCT = "Style Attribute Variant"


def execute():
	product, item = frappe.qb.DocType(PRODUCT), frappe.qb.DocType("Item")
	rows = (
		frappe.qb.from_(product)
		.join(item)
		.on(item.name == product.item_style)
		.select(product.name, product.attribute_value, item.item_name)
		.where(product.display_name == item.item_name)
		.run(as_dict=True)
	)
	names = {row.name: get_product_name(row.item_name, row.attribute_value) for row in rows}
	changes = {
		row.name: {"display_name": names[row.name]} for row in rows if names[row.name] != row.item_name
	}
	if not changes:
		return
	frappe.db.bulk_update(PRODUCT, changes, update_modified=False)
	enqueue_full_rebuild(deduplicate=True)
