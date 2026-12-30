import frappe
from frappe.rate_limiter import rate_limit

from commera.orders.returns import (
	get_return_qty,
	get_return_state,
	get_returned_items_map,
	make_return_note,
)
from commera.orders.returns import (
	return_items as execute_return_items,
)
from commera.platform.db import retry_on_deadlock


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60, user_based=True)
@retry_on_deadlock
def return_items(sales_order_id: str, items: list | str):
	return execute_return_items(sales_order_id, items)


@frappe.whitelist()
def get_returned_items(sales_order_id: str):
	return get_returned_items_map(sales_order_id)
