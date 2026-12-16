"""What a buyer reads about taxes: one line for added tax and one for included tax, each with the rows
behind it. Checkout, orders and invoices only format these amounts, they never recalculate them."""

from frappe import _
from frappe.utils import flt

# Enough for any currency; display rounds to the currency's own precision.
TOTAL_PRECISION = 9


def summarize_taxes(lines: list[dict]) -> dict:
	"""`lines` are charge lines with `label`, `amount` and `included`. Zero rows are left out."""
	return {
		"added": get_tax_group([line for line in lines if not line.get("included")]),
		"included": get_tax_group([line for line in lines if line.get("included")]),
	}


def get_tax_group(lines: list[dict]) -> dict | None:
	components = [
		{"label": line.get("label") or line.get("description") or _("Tax"), "amount": flt(line["amount"])}
		for line in lines
		if flt(line["amount"])
	]
	if not components:
		return None
	return {
		"label": get_group_label(components),
		"total": flt(sum(line["amount"] for line in components), TOTAL_PRECISION),
		"lines": components,
	}


def get_group_label(components: list[dict]) -> str:
	return components[0]["label"] if len(components) == 1 else _("Tax")
