"""Who an order bills: the name and tax ID its invoice prints. This identity is kept apart from where the
order is delivered or picked up, so a delivery change never changes who is billed."""


def get_billing_identity(doc) -> dict:
	"""`doc` is a Quotation, Sales Order or Sales Invoice."""
	return {"name": doc.get("customer_name") or None, "tax_id": doc.get("tax_id") or None}
