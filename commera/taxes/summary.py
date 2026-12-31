"""What a buyer reads about taxes: one line for added tax and one for included tax, each with the rows
behind it. Checkout, orders and invoices only format these amounts, they never recalculate them."""

import re

from frappe import _
from frappe.utils import cstr, flt

# Enough for any currency; display rounds to the currency's own precision.
TOTAL_PRECISION = 9
GST_COMPONENT = re.compile(r"^(?:CGST|SGST|UTGST|IGST|GST|(?:GST )?Cess)\b", re.IGNORECASE)
ACCOUNT_PREFIX = re.compile(r"^(?:output|input)\s+tax\s+", re.IGNORECASE)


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
	if len(components) == 1:
		return components[0]["label"]
	return _("GST") if all(GST_COMPONENT.match(line["label"]) for line in components) else _("Tax")


def get_tax_label(description: str | None, account_head: str | None, abbr: str | None) -> str:
	"""A row's buyer-facing name: its description, else its account without "Output Tax" and the
	company suffix. `Output Tax CGST - LSD` reads `CGST`."""
	label = cstr(description).strip() or ACCOUNT_PREFIX.sub("", cstr(account_head).strip())
	if abbr and label.endswith(f" - {abbr}"):
		label = label[: -(len(abbr) + 3)].strip()
	return label or _("Tax")
