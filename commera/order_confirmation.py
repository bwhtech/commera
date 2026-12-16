"""A store order is confirmed when its Sales Order submits: at payment, or when a merchant confirms COD.
`commera_order_confirmed` handlers get the order name after that commit; a failing one is only logged."""

from functools import partial

import frappe

from commera.sdk import STORE_ORDER_TYPE

HOOK = "commera_order_confirmed"


def on_sales_order_submit(doc, method=None):
	if doc.order_type != STORE_ORDER_TYPE:
		return
	for handler in get_handlers():
		frappe.db.after_commit.add(partial(run_handler, handler, doc.name))


def get_handlers() -> list[str]:
	return frappe.get_hooks(HOOK)


def run_handler(handler: str, sales_order: str):
	try:
		frappe.get_attr(handler)(sales_order)
	except Exception:
		frappe.log_error(
			f"Order confirmation handler {handler} failed",
			reference_doctype="Sales Order",
			reference_name=sales_order,
		)
