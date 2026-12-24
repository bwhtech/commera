import frappe

# Commera opened these after submit; nothing saves them on a submitted Shipment now.
FIELDS = ("service_provider", "shipment_id", "shipment_amount", "carrier_service")


def execute():
	# Sites that never had Commera's shipping provider field have nothing to copy.
	if frappe.db.has_column("Shipment", "custom_shipping_provider"):
		copy_shipping_provider()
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


def copy_shipping_provider():
	shipment = frappe.qb.DocType("Shipment")
	(
		frappe.qb.update(shipment)
		.set(shipment.service_provider, shipment.custom_shipping_provider)
		.where(shipment.docstatus == 1)
		.where(shipment.custom_shipping_provider.notnull() & (shipment.custom_shipping_provider != ""))
		.run()
	)
