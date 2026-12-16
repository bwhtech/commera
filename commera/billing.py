"""Who an order bills: the name and tax ID its invoice prints. This identity is kept apart from where the
order is delivered or picked up, so a delivery change never changes who is billed."""


def get_billing_identity(doc) -> dict:
	"""`doc` is a Quotation, Sales Order or Sales Invoice. Business details from checkout come first."""
	business_tax_id = doc.get("commera_billing_tax_id")
	return {
		"name": (business_tax_id and doc.get("commera_billing_name")) or doc.get("customer_name") or None,
		"tax_id": business_tax_id or doc.get("billing_address_gstin") or doc.get("tax_id") or None,
		"is_business": bool(business_tax_id),
	}
