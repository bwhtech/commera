"""Commera relationships exposed to Frappe's automation_engine."""

import frappe
from frappe.automation_engine.relationships import AutomationRelationshipProvider


class CommeraRelationshipProvider(AutomationRelationshipProvider):
	def get_definitions(self, source_doctype: str) -> list[dict]:
		return [
			{key: value for key, value in definition.items() if key != "resolve"}
			for definition in DEFINITIONS.get(source_doctype, [])
		]

	def resolve(self, source_doc, relationship: str, params: dict) -> list[dict]:
		for definition in DEFINITIONS.get(source_doc.doctype, []):
			if definition["name"] == relationship:
				return definition["resolve"](source_doc)
		frappe.throw(frappe._("Unknown Commera relationship: {0}").format(relationship))


def link_reference(doctype: str, fieldname: str):
	def _resolve(doc):
		name = doc.get(fieldname)
		return [{"doctype": doctype, "name": name}] if name else []

	return _resolve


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
}
