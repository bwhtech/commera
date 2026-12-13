import frappe
from frappe import _
from frappe.utils.data import cint, flt, fmt_money, getdate, nowdate

from commera.b2b.settings import get_b2b_settings, get_buyer_customer, is_approved_b2b_buyer
from commera.utils import get_store_currency


def get_b2b_price_list(currency: str, user: str | None = None) -> str | None:
	"""Approved buyer's wholesale Price List when its currency matches the active market."""
	settings = get_b2b_settings()
	if not settings.enabled:
		return None
	customer = get_buyer_customer(user)
	if not is_approved_b2b_buyer(user=user, customer=customer):
		return None

	for candidate in (customer.default_price_list, settings.default_price_list):
		if not candidate:
			continue
		pl = frappe.get_cached_value("Price List", candidate, ["enabled", "selling", "currency"], as_dict=True)
		if pl and cint(pl.enabled) and cint(pl.selling) and pl.currency == currency:
			return candidate
	return None


def get_item_moqs(item_codes: list[str]) -> dict[str, float]:
	"""Minimum order quantity per item from ERPNext Item.min_order_qty (template fallback)."""
	codes = list(dict.fromkeys(code for code in item_codes if code))
	if not codes:
		return {}
	rows = frappe.get_all(
		"Item",
		filters={"name": ("in", codes)},
		fields=["name", "min_order_qty", "variant_of"],
	)
	template_codes = list({row.variant_of for row in rows if row.variant_of and not flt(row.min_order_qty)})
	template_moqs = {}
	if template_codes:
		template_moqs = {
			row.name: flt(row.min_order_qty)
			for row in frappe.get_all(
				"Item", filters={"name": ("in", template_codes)}, fields=["name", "min_order_qty"]
			)
		}
	return {
		row.name: flt(row.min_order_qty) or template_moqs.get(row.variant_of, 0.0)
		for row in rows
		if flt(row.min_order_qty) or template_moqs.get(row.variant_of, 0.0)
	}


def get_volume_pricing_tiers(
	item_codes: list[str], *, user: str | None = None, currency: str | None = None
) -> dict[str, list[dict]]:
	"""Active ERPNext selling Pricing Rules with min_qty > 1 for display on product pages."""
	codes = list(dict.fromkeys(code for code in item_codes if code))
	if not codes or not get_b2b_settings().enabled:
		return {}

	items = frappe.get_all(
		"Item",
		filters={"name": ("in", codes)},
		fields=["name", "item_group", "variant_of"],
	)
	if not items:
		return {}

	customer = get_buyer_customer(user)
	customer_name = customer.name if customer else None
	customer_group = (
		frappe.get_cached_value("Customer", customer_name, "customer_group") if customer_name else None
	)
	today = getdate(nowdate())
	currency = currency or get_store_currency()

	all_item_codes = list({row.name for row in items} | {row.variant_of for row in items if row.variant_of})
	item_groups = list({row.item_group for row in items if row.item_group})

	rule_item_links = frappe.get_all(
		"Pricing Rule Item Code",
		filters={"item_code": ("in", all_item_codes), "parenttype": "Pricing Rule"},
		fields=["parent", "item_code"],
	)
	rule_group_links = (
		frappe.get_all(
			"Pricing Rule Item Group",
			filters={"item_group": ("in", item_groups), "parenttype": "Pricing Rule"},
			fields=["parent", "item_group"],
		)
		if item_groups
		else []
	)
	rule_names = list({row.parent for row in rule_item_links} | {row.parent for row in rule_group_links})
	if not rule_names:
		return {}

	rules = frappe.get_all(
		"Pricing Rule",
		filters={
			"name": ("in", rule_names),
			"selling": 1,
			"disable": 0,
			"coupon_code_based": 0,
			"price_or_product_discount": "Price",
			"min_qty": (">", 1),
		},
		fields=[
			"name",
			"title",
			"apply_on",
			"applicable_for",
			"customer",
			"customer_group",
			"currency",
			"min_qty",
			"max_qty",
			"rate_or_discount",
			"rate",
			"discount_percentage",
			"discount_amount",
			"valid_from",
			"valid_upto",
		],
		order_by="min_qty asc",
	)
	valid_rules = {}
	for rule in rules:
		if not _rule_matches(rule, today, currency, customer_name, customer_group):
			continue
		valid_rules[rule.name] = rule

	if not valid_rules:
		return {}

	by_item: dict[str, list] = {}
	for link in rule_item_links:
		if link.parent in valid_rules:
			by_item.setdefault(link.item_code, []).append(valid_rules[link.parent])
	by_group: dict[str, list] = {}
	for link in rule_group_links:
		if link.parent in valid_rules:
			by_group.setdefault(link.item_group, []).append(valid_rules[link.parent])

	tiers_by_code: dict[str, list[dict]] = {}
	for row in items:
		matched = [
			*by_item.get(row.name, []),
			*(by_item.get(row.variant_of, []) if row.variant_of else []),
			*(by_group.get(row.item_group, []) if row.item_group else []),
		]
		seen_min: dict[float, dict] = {}
		for rule in matched:
			min_qty = flt(rule.min_qty)
			tier = _format_tier(rule)
			if tier and min_qty not in seen_min:
				seen_min[min_qty] = tier
		if seen_min:
			tiers_by_code[row.name] = [seen_min[key] for key in sorted(seen_min)]
	return tiers_by_code


def _rule_matches(rule, today, currency: str, customer_name: str | None, customer_group: str | None) -> bool:
	if rule.valid_from and getdate(rule.valid_from) > today:
		return False
	if rule.valid_upto and getdate(rule.valid_upto) < today:
		return False
	if rule.currency and rule.currency != currency:
		return False
	if rule.applicable_for == "Customer" and rule.customer != customer_name:
		return False
	if rule.applicable_for == "Customer Group" and rule.customer_group != customer_group:
		return False
	return rule.applicable_for in ("", None, "Customer", "Customer Group")


def _format_tier(rule) -> dict | None:
	kind = rule.rate_or_discount
	if kind == "Rate" and flt(rule.rate) > 0:
		return {
			"min_qty": cint(rule.min_qty),
			"max_qty": cint(rule.max_qty) or None,
			"kind": "rate",
			"rate": flt(rule.rate),
			"discount_percentage": None,
			"discount_amount": None,
			"title": rule.title or rule.name,
		}
	if kind == "Discount Percentage" and flt(rule.discount_percentage) > 0:
		return {
			"min_qty": cint(rule.min_qty),
			"max_qty": cint(rule.max_qty) or None,
			"kind": "discount_percentage",
			"rate": None,
			"discount_percentage": flt(rule.discount_percentage),
			"discount_amount": None,
			"title": rule.title or rule.name,
		}
	if kind == "Discount Amount" and flt(rule.discount_amount) > 0:
		return {
			"min_qty": cint(rule.min_qty),
			"max_qty": cint(rule.max_qty) or None,
			"kind": "discount_amount",
			"rate": None,
			"discount_percentage": None,
			"discount_amount": flt(rule.discount_amount),
			"title": rule.title or rule.name,
		}
	return None


def validate_b2b_order_constraints(quotation, *, for_quote: bool = False):
	"""Enforce ERPNext Item.min_order_qty and B2B minimum order value on direct B2B checkout."""
	settings = get_b2b_settings()
	if not settings.enabled:
		return
	customer = get_buyer_customer()
	if not is_approved_b2b_buyer(customer=customer):
		return

	item_codes = [row.item_code for row in quotation.items if not row.get("is_free_item")]
	moqs = get_item_moqs(item_codes)
	for row in quotation.items:
		if row.get("is_free_item"):
			continue
		moq = moqs.get(row.item_code, 0.0)
		if moq > 1 and flt(row.qty) < moq:
			frappe.throw(
				_("{0} requires a minimum order quantity of {1}.").format(
					row.item_name or row.item_code, cint(moq) if moq == int(moq) else moq
				),
				title=_("Minimum Quantity Not Met"),
			)

	if not for_quote and settings.min_order_amount > 0 and flt(quotation.net_total) < settings.min_order_amount:
		frappe.throw(
			_("B2B orders require a minimum subtotal of {0}. You can still submit a quote request.").format(
				fmt_money(settings.min_order_amount, currency=quotation.currency)
			),
			title=_("Minimum Order Amount"),
		)
