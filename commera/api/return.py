import frappe

from commera.orders.returns import (
	get_return_qty,
	get_return_state,
	get_returned_items_map,
	make_return_note,
)
from commera.orders.returns import (
	return_items as execute_return_items,
)


@frappe.whitelist()
def return_items(sales_order_id: str, items: list | str):
	return execute_return_items(sales_order_id, items)


@frappe.whitelist()
def get_returned_items(sales_order_id: str):
	return get_returned_items_map(sales_order_id)
