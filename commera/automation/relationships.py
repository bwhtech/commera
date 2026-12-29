"""Commera relationships exposed to Frappe's automation_engine."""

import frappe
from frappe.automation_engine.relationships import MAX_RELATED_ROWS, AutomationRelationshipProvider

from commera.sdk import STORE_ORDER_TYPE


class CommeraRelationshipProvider(AutomationRelationshipProvider):
	def get_definitions(self, source_doctype: str) -> list[dict]:
		return [
			{key: value for key, value in definition.items() if key not in ("resolve", "linked")}
			for definition in DEFINITIONS.get(source_doctype, [])
		]

	def resolve(self, source_doc, relationship: str, params: dict) -> list[dict]:
		return get_definition(source_doc.doctype, relationship)["resolve"](source_doc)

	def query(self, source_doc, relationship: str, filters: list, limit: int) -> list[dict]:
		definition = get_definition(source_doc.doctype, relationship)
		linked = definition.get("linked")
		if not linked:
			return super().query(source_doc, relationship, filters, limit)
		doctype, link_filters = linked(source_doc)
		names = frappe.get_list(doctype, filters=[*link_filters, *filters], pluck="name", limit=limit)
		return [{"doctype": doctype, "name": name} for name in names]


def get_definition(source_doctype: str, relationship: str) -> dict:
	for definition in DEFINITIONS.get(source_doctype, []):
		if definition["name"] == relationship:
			return definition
	frappe.throw(frappe._("Unknown Commera relationship: {0}").format(relationship))


def link_reference(doctype: str, fieldname: str):
	def _resolve(doc):
		name = doc.get(fieldname)
		return [{"doctype": doctype, "name": name}] if name else []

	return _resolve


def resolve_quotation_customer(doc) -> list[dict]:
	if doc.get("quotation_to") != "Customer" or not doc.get("party_name"):
		return []
	return [{"doctype": "Customer", "name": doc.party_name}]


def resolve_review_customer(doc) -> list[dict]:
	if doc.get("sales_order"):
		customer = frappe.db.get_value("Sales Order", doc.sales_order, "customer")
		if customer:
			return [{"doctype": "Customer", "name": customer}]
	if doc.get("owner"):
		customer = frappe.db.get_value("Portal User", {"user": doc.owner, "parenttype": "Customer"}, "parent")
		if customer:
			return [{"doctype": "Customer", "name": customer}]
	return []


def customer_store_order_filters(doc) -> tuple[str, list]:
	return (
		"Sales Order",
		[["customer", "=", doc.name], ["order_type", "=", STORE_ORDER_TYPE], ["docstatus", "=", 1]],
	)


def resolve_customer_store_orders(doc) -> list[dict]:
	doctype, filters = customer_store_order_filters(doc)
	names = frappe.get_list(doctype, filters=filters, pluck="name", limit=MAX_RELATED_ROWS)
	return [{"doctype": doctype, "name": name} for name in names]


DEFINITIONS: dict[str, list[dict]] = {
	"Commera Abandoned Checkout": [
		{
			"name": "cart",
			"label": "Cart",
			"cardinality": "one",
			"target_doctype": "Commera Cart",
			"resolve": link_reference("Commera Cart", "cart"),
		},
		{
			"name": "quotation",
			"label": "Quotation",
			"cardinality": "one",
			"target_doctype": "Quotation",
			"resolve": link_reference("Quotation", "quotation"),
		},
		{
			"name": "recovered_order",
			"label": "Recovered Order",
			"cardinality": "one",
			"target_doctype": "Sales Order",
			"resolve": link_reference("Sales Order", "recovered_order"),
		},
	],
	"Sales Order": [
		{
			"name": "customer",
			"label": "Customer",
			"cardinality": "one",
			"target_doctype": "Customer",
			"resolve": link_reference("Customer", "customer"),
		},
	],
	"Customer": [
		{
			"name": "store_orders",
			"label": "Store Orders",
			"cardinality": "many",
			"target_doctype": "Sales Order",
			"resolve": resolve_customer_store_orders,
			"linked": customer_store_order_filters,
		},
	],
	"Quotation": [
		{
			"name": "customer",
			"label": "Customer",
			"cardinality": "one",
			"target_doctype": "Customer",
			"resolve": resolve_quotation_customer,
		},
	],
	"Product Review": [
		{
			"name": "sales_order",
			"label": "Sales Order",
			"cardinality": "one",
			"target_doctype": "Sales Order",
			"resolve": link_reference("Sales Order", "sales_order"),
		},
		{
			"name": "variant",
			"label": "Product",
			"cardinality": "one",
			"target_doctype": "Style Attribute Variant",
			"resolve": link_reference("Style Attribute Variant", "variant"),
		},
		{
			"name": "customer",
			"label": "Customer",
			"cardinality": "one",
			"target_doctype": "Customer",
			"resolve": resolve_review_customer,
		},
	],
	"OOS Notify Subscription": [
		{
			"name": "item",
			"label": "Item",
			"cardinality": "one",
			"target_doctype": "Item",
			"resolve": link_reference("Item", "item"),
		},
	],
	"Commera Gift Card": [
		{
			"name": "customer",
			"label": "Customer",
			"cardinality": "one",
			"target_doctype": "Customer",
			"resolve": link_reference("Customer", "customer"),
		},
		{
			"name": "sales_order",
			"label": "Sales Order",
			"cardinality": "one",
			"target_doctype": "Sales Order",
			"resolve": link_reference("Sales Order", "sales_order"),
		},
	],
}
