import frappe

# Commera opened these after submit; nothing saves them on a submitted Shipment now.
FIELDS = ("service_provider", "shipment_id", "shipment_amount", "carrier_service")


def execute():
	frappe.db.delete(
		"Property Setter",
		{
			"doc_type": "Shipment",
			"field_name": ("in", FIELDS),
			"property": "allow_on_submit",
			"value": "1",
		},
	)
	frappe.clear_cache(doctype="Shipment")
