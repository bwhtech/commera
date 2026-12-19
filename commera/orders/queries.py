# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe

from commera.sdk import STORE_ORDER_TYPE


def get_permitted_orders_query(fields: list, **kwargs):
	"""A Sales Order query narrowed to the rows the session user may read, User Permissions included."""
	return frappe.qb.get_query("Sales Order", fields=fields, ignore_permissions=False, **kwargs)


def is_webshop_order(sales_order):
	"""Drafts count: a COD order is placed as a draft and is real revenue; only cancelled orders are out."""
	return (sales_order.docstatus < 2) & (sales_order.order_type == STORE_ORDER_TYPE)
