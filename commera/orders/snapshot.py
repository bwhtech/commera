"""What an order event says about its order."""

import frappe
from frappe.query_builder import DocType
from frappe.query_builder.functions import Coalesce
from frappe.utils import cstr, flt
from pypika.functions import NullIf

from commera.discounts.allocations import get_allocations

SHIPPING_ADDRESS_FIELDS = (
	"address_title",
	"address_line1",
	"address_line2",
	"city",
	"state",
	"pincode",
	"country",
	"phone",
)


def get_order_snapshot(sales_order: str | int) -> dict:
	sales_order_table = DocType("Sales Order")
	order = (
		add_shipping_address(frappe.qb.from_(sales_order_table), sales_order_table)
		.select(
			sales_order_table.customer,
			sales_order_table.currency,
			sales_order_table.grand_total,
			sales_order_table.custom_ecommerce_payment_mode,
			sales_order_table.docstatus,
			sales_order_table.custom_discount_allocations,
		)
		.where(sales_order_table.name == sales_order)
		.run(as_dict=True)[0]
	)
	return {
		"customer": order.customer,
		"currency": order.currency,
		"grand_total": flt(order.grand_total),
		"payment_mode": order.custom_ecommerce_payment_mode,
		"docstatus": order.docstatus,
		"shipping_address": get_shipping_address(order),
		"discounts": get_allocations(order),
	}


def read_shipping_addresses(sales_orders: list) -> dict:
	sales_order_table = DocType("Sales Order")
	rows = (
		add_shipping_address(frappe.qb.from_(sales_order_table), sales_order_table)
		.select(sales_order_table.name)
		.where(sales_order_table.name.isin(sales_orders))
		.run(as_dict=True)
	)
	return {cstr(row.name): get_shipping_address(row) for row in rows}


def add_shipping_address(query, sales_order_table):
	# ERPNext ships to the billing address when the order has no shipping address of its own.
	address = DocType("Address")
	address_name = Coalesce(
		NullIf(sales_order_table.shipping_address_name, ""), sales_order_table.customer_address
	)
	return (
		query.left_join(address)
		.on(address.name == address_name)
		.select(
			address.name.as_("address_name"),
			*(address[field].as_(f"address_{field}") for field in SHIPPING_ADDRESS_FIELDS),
		)
	)


def get_shipping_address(row) -> dict | None:
	if not row.address_name:
		return None
	return {"name": row.address_name, **{field: row[f"address_{field}"] for field in SHIPPING_ADDRESS_FIELDS}}
