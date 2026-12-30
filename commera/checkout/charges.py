import erpnext
import frappe
from frappe import _
from frappe.model import child_table_fields, default_fields
from frappe.utils.data import cstr, flt

from commera.checkout.cod import COD_CHARGE_DESCRIPTION, get_charge_account_head, get_cod_configuration
from commera.checkout.plugin_hooks import PLUGIN_FEE_FIELD, get_plugin_fee_rows
from commera.gift_cards.checkout import (
	has_gift_card_items,
)
from commera.plugins.hooks import get_handlers
from commera.shipping.coverage import get_store_shipping_rule
from commera.shipping.pricing import get_charge_account as get_rule_account
from commera.taxes.summary import get_tax_label, summarize_taxes

# The Actual charge row the chosen option posts through, marked separately from template taxes.
DELIVERY_CHARGE_DESCRIPTION = "Delivery Charges"
CART_CHARGE_FIELD = "commera_cart_charge"


def get_charge_lines(taxes, shipping_rule: str | None, quotation=None) -> dict:
	"""Use cart provenance for checkout and retain the historical order fallback without a quotation."""
	rule = get_shipping_rule_accounts(shipping_rule)
	charge_lines = {"shipping": 0.0, "cod_charge": 0.0, "plugin_fees": [], "taxes": []}
	tax_lines = []
	abbr = get_company_abbr(quotation.company) if quotation else None
	for row in taxes:
		description = cstr(row.description).strip()
		kind = get_charge_line_kind(row, rule, quotation)
		amount = flt(row.tax_amount)
		if kind == "plugin":
			charge_lines["plugin_fees"].append({"description": description, "amount": amount})
		elif kind == "cod":
			charge_lines["cod_charge"] += amount
		elif kind == "shipping":
			charge_lines["shipping"] += amount
		else:
			label = get_tax_label(description, row.get("account_head"), abbr)
			description = label
			included = bool(row.get("included_in_print_rate"))
			if included:
				description = _("{0} (included)").format(description)
				after_discount = row.get("tax_amount_after_discount_amount")
				if quotation and flt(quotation.discount_amount) and after_discount is not None:
					amount = flt(after_discount)
			tax_lines.append({"label": label, "amount": amount, "included": included})
			charge_lines["taxes"].append(
				{
					"description": description,
					"amount": amount,
					**({"included": True} if included else {}),
				}
			)
	charge_lines["tax_summary"] = summarize_taxes(tax_lines)
	return charge_lines


def get_charge_amount(quotation) -> float:
	return flt(quotation.grand_total if quotation.is_rounded_total_disabled() else quotation.rounded_total)


def get_order_charge_lines(sales_order: str, shipping_rule: str | None) -> dict:
	return get_charge_lines(read_order_taxes([sales_order]).get(cstr(sales_order), []), shipping_rule)


def read_order_taxes(order_names: list) -> dict[str, list]:
	taxes_by_order = {}
	for row in frappe.get_all(
		"Sales Taxes and Charges",
		filters={"parent": ["in", [cstr(name) for name in order_names]], "parenttype": "Sales Order"},
		fields=[
			"parent",
			"description",
			"charge_type",
			"account_head",
			"cost_center",
			"tax_amount",
			"included_in_print_rate",
			PLUGIN_FEE_FIELD,
			CART_CHARGE_FIELD,
		],
		order_by="idx asc",
	):
		taxes_by_order.setdefault(cstr(row.parent), []).append(row)
	return taxes_by_order


def clear_pickup_charges(quotation):
	quotation.taxes = [
		row for row in quotation.taxes if get_cart_charge_kind(row, quotation) in (None, "plugin")
	]
	quotation.shipping_rule = None
	reindex_taxes(quotation)
	quotation.calculate_taxes_and_totals()


def get_cod_charge(quotation) -> float:
	"""The fee and its threshold are in company currency, as a Shipping Rule's amounts are."""
	if has_gift_card_items(quotation):
		return 0.0
	applicable_below, cod_charge = get_cod_configuration()
	conversion_rate = flt(quotation.conversion_rate) or 1.0
	base_amount = flt(get_charge_amount(quotation) * conversion_rate, quotation.precision("base_grand_total"))
	if not applicable_below or not cod_charge or flt(applicable_below) < base_amount:
		return 0.0
	return flt(flt(cod_charge) / conversion_rate, quotation.precision("tax_amount", "taxes"))


def add_cod_charge(quotation, cod_charge: float, account_head: str | None):
	quotation.taxes = [row for row in quotation.taxes if get_cart_charge_kind(row, quotation) != "cod"]
	reindex_taxes(quotation)
	quotation.append(
		"taxes",
		{
			"doctype": "Sales Taxes and Charges",
			"description": COD_CHARGE_DESCRIPTION,
			CART_CHARGE_FIELD: "cod",
			"charge_type": "Actual",
			"account_head": account_head,
			# As saving fills it, so the cart preview prices the same rows as the placed order.
			"cost_center": erpnext.get_default_cost_center(quotation.company),
			"tax_amount": cod_charge,
			# ERPNext's validate_inclusive_tax refuses an inclusive Actual charge; pinned against a site default of 1.
			"included_in_print_rate": 0,
		},
	)
	keep_shipping_rule_last(quotation)
	quotation.calculate_taxes_and_totals()


def set_delivery_charge_row(quotation, amount: float, title: str, *, recalculate: bool = True):
	"""Replace the delivery fee with an Actual charge row for the chosen option.

	The Shipping Rule's row is dropped first: clearing only the link leaves its tax row and double-charges.
	"""
	remove_shipping_rule_row(quotation)
	quotation.shipping_rule = None
	remove_delivery_charge_row(quotation)

	if amount > 0:
		quotation.append(
			"taxes",
			{
				"doctype": "Sales Taxes and Charges",
				"description": f"{DELIVERY_CHARGE_DESCRIPTION} - {title}",
				CART_CHARGE_FIELD: "delivery",
				"charge_type": "Actual",
				"account_head": get_charge_account(get_store_shipping_rule()),
				"tax_amount": amount,
				# ERPNext refuses an inclusive Actual charge, and a site default of 1 would fail checkout.
				"included_in_print_rate": 0,
			},
		)

	if recalculate:
		quotation.calculate_taxes_and_totals()


def remove_delivery_charge_row(quotation):
	quotation.taxes = [row for row in quotation.taxes if get_cart_charge_kind(row, quotation) != "delivery"]
	reindex_taxes(quotation)


def remove_shipping_rule_row(quotation):
	"""Remove only the row Commera added, even if a template uses the same account."""
	quotation.taxes = [
		row for row in quotation.taxes if get_cart_charge_kind(row, quotation) != "shipping_rule"
	]
	reindex_taxes(quotation)


def keep_shipping_rule_last(quotation):
	"""ERPNext's Shipping Rule sets the last Actual row on its account. Add the rule's own row if missing and move
	it last, so a COD fee, app fee or template tax on that account keeps its amount."""
	if not quotation.shipping_rule:
		return
	shipping_rows = [
		row for row in quotation.taxes if get_cart_charge_kind(row, quotation) == "shipping_rule"
	]
	if not shipping_rows:
		existing_rows = quotation.taxes
		quotation.taxes = []
		try:
			frappe.get_cached_doc("Shipping Rule", quotation.shipping_rule).apply(quotation)
			shipping_rows = quotation.taxes
			for row in shipping_rows:
				row.set(CART_CHARGE_FIELD, "shipping_rule")
		finally:
			quotation.taxes = existing_rows
	quotation.taxes = [row for row in quotation.taxes if row not in shipping_rows] + shipping_rows
	reindex_taxes(quotation)


def is_cart_charge(row, quotation) -> bool:
	return bool(get_cart_charge_kind(row, quotation))


def get_cart_charge_kind(row, quotation) -> str | None:
	"""Recognize saved legacy charges without claiming the applied template's rows."""
	if row.get(PLUGIN_FEE_FIELD):
		return "plugin"
	if marker := row.get(CART_CHARGE_FIELD):
		return None if marker == "tax_template" else marker
	if is_applied_template_row(row, quotation):
		return None
	if row.charge_type != "Actual":
		return None
	description = cstr(row.description).strip()
	from commera.checkout.plugin_hooks import get_plugin_fee_rows
	from commera.plugins.hooks import get_handlers

	fees = get_plugin_fee_rows(quotation, get_handlers("commera_hooks", "cart_fees"), strict=False)
	if any(row.account_head == fee["account_head"] and description == fee["description"] for fee in fees):
		return "plugin"
	rule_name = quotation.shipping_rule or get_store_shipping_rule()
	rule = get_shipping_rule_accounts(rule_name)
	if rule and row.account_head == rule.account:
		label = frappe.get_cached_value("Shipping Rule", rule_name, "label")
		if description == cstr(label).strip():
			return "shipping_rule"
	charge_account = frappe.get_cached_value("Commera Settings", "Commera Settings", "charge_account_head")
	if row.account_head == (get_rule_account(get_store_shipping_rule()) or charge_account):
		if description.startswith(f"{DELIVERY_CHARGE_DESCRIPTION} - "):
			return "delivery"
	if row.account_head == charge_account and description == COD_CHARGE_DESCRIPTION.strip():
		return "cod"
	return None


def is_applied_template_row(row, quotation) -> bool:
	"""Consume each template match once, in quotation order, excluding marked charges."""

	remaining = get_template_rows(quotation.taxes_and_charges)
	for candidate in quotation.taxes:
		if candidate.get(PLUGIN_FEE_FIELD) or candidate.get(CART_CHARGE_FIELD) not in (
			None,
			"",
			"tax_template",
		):
			continue
		for index, tax in enumerate(remaining):
			if matches_tax_row(candidate, tax):
				remaining.pop(index)
				if candidate is row:
					return True
				break
		if candidate is row:
			return False
	return False


def matches_tax_row(row, tax) -> bool:
	amount = "tax_amount" if row.charge_type == "Actual" else "rate"
	return all(
		row.get(key) == tax.get(key) for key in ("account_head", "charge_type", "description")
	) and flt(row.get(amount)) == flt(tax.get(amount))


def get_charge_line_kind(row, rule, quotation=None) -> str:
	description = cstr(row.description).strip()
	kind = get_cart_charge_kind(row, quotation) if quotation else row.get(CART_CHARGE_FIELD)
	if kind == "plugin" or (quotation is None and row.get(PLUGIN_FEE_FIELD)):
		return "plugin"
	if kind == "cod" or (quotation is None and description == COD_CHARGE_DESCRIPTION.strip()):
		return "cod"
	if kind in ("delivery", "shipping_rule") or (
		quotation is None
		and (description.startswith(DELIVERY_CHARGE_DESCRIPTION) or is_shipping_rule_row(row, rule))
	):
		return "shipping"
	return "tax"


def get_shipping_rule_accounts(shipping_rule: str | None):
	if not shipping_rule:
		return None
	return frappe.get_cached_value("Shipping Rule", shipping_rule, ["account", "cost_center"], as_dict=True)


def is_shipping_rule_row(row, rule) -> bool:
	return bool(
		rule
		and row.charge_type == "Actual"
		and row.account_head == rule.account
		and row.cost_center == rule.cost_center
	)


def reindex_taxes(quotation):
	for index, row in enumerate(quotation.taxes, start=1):
		row.idx = index


def get_charge_account(shipping_rule: str | None) -> str:
	"""The store Shipping Rule's account when it has one, else the store's charge account head."""
	return get_rule_account(shipping_rule) or get_charge_account_head()


def get_company_abbr(company: str | None) -> str | None:
	return frappe.get_cached_value("Company", company, "abbr") if company else None


def apply_plugin_fees(quotation):
	"""Set quotation.flags.strict_plugin_fees at checkout: a failing fee hook then blocks it, while on a cart
	edit the fee is only left out, so a broken app never stops a shopper changing their cart."""
	keep_shipping_rule_last(quotation)
	handlers = get_handlers("commera_hooks", "cart_fees")
	if any(get_cart_charge_kind(row, quotation) == "plugin" for row in quotation.taxes):
		# Dropped before the hooks run, so a fee priced on the grand total never compounds on its own last value.
		quotation.taxes = [row for row in quotation.taxes if get_cart_charge_kind(row, quotation) != "plugin"]
		reindex_taxes(quotation)
		quotation.calculate_taxes_and_totals()
	if not handlers:
		return

	for fee_row in get_plugin_fee_rows(quotation, handlers, strict=bool(quotation.flags.strict_plugin_fees)):
		quotation.append("taxes", fee_row)
	keep_shipping_rule_last(quotation)
	quotation.calculate_taxes_and_totals()


TEMPLATE_DOCTYPE = "Sales Taxes and Charges Template"


def get_template_rows(template: str | None) -> list[dict]:
	"""Read without the shopper's permission, like the rest of cart pricing."""
	if not template:
		return []
	skipped = {*default_fields, *child_table_fields}
	rows = frappe.get_cached_doc(TEMPLATE_DOCTYPE, template).taxes
	return [{key: value for key, value in row.as_dict().items() if key not in skipped} for row in rows]
