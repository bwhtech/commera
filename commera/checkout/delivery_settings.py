import frappe
from frappe.utils import flt

from commera.gift_cards.checkout import get_shippable_base_net_total, has_gift_card_items, is_digital_only_doc
from commera.shipping.pricing import get_enabled_services


def get_delivery_configuration():
	shoe_arena_settings = frappe.get_cached_doc("Commera Settings")
	if not shoe_arena_settings.shipping_rule:
		return 0, 0
	shipping_rule = frappe.get_cached_doc("Shipping Rule", shoe_arena_settings.shipping_rule)
	if (
		not shipping_rule
		or shipping_rule.disabled
		or shipping_rule.calculate_based_on != "Net Total"
		or not shipping_rule.conditions
	):
		return 0, 0
	free_condition = next(
		(condition for condition in shipping_rule.conditions if condition.free_shipping), None
	)
	if not free_condition:
		condition = shipping_rule.conditions[0]
		return condition.shipping_amount, condition.to_value
	charge = next(
		(condition.shipping_amount for condition in shipping_rule.conditions if not condition.free_shipping),
		0,
	)
	return charge, free_condition.from_value


def get_free_delivery(doc) -> dict:
	"""Judged as ERPNext's Shipping Rule judges it: on base_net_total, which is after every discount."""
	if is_digital_only_doc(doc):
		return {"free_delivery_above": None, "free_delivery_shortfall": 0}
	settings = frappe.get_cached_doc("Commera Settings")
	rule = frappe.get_cached_doc("Shipping Rule", settings.shipping_rule) if settings.shipping_rule else None
	if not rule or rule.disabled or rule.calculate_based_on != "Net Total":
		return {"free_delivery_above": None, "free_delivery_shortfall": 0}
	# A band charging nothing is free too, ticked or not. A delivery option's band counts while it is enabled.
	enabled_services = {service["name"] for service in get_enabled_services()}
	free_bands = [
		condition
		for condition in rule.conditions
		if (condition.free_shipping or not flt(condition.shipping_amount))
		and (not condition.get("shipping_service") or condition.shipping_service in enabled_services)
	]
	free_band = min(free_bands, key=lambda condition: flt(condition.from_value), default=None)
	if not free_band:
		return {"free_delivery_above": None, "free_delivery_shortfall": 0}
	conversion_rate = flt(doc.get("conversion_rate")) or 1
	eligible_net_total = (
		get_shippable_base_net_total(doc) if has_gift_card_items(doc) else flt(doc.get("base_net_total"))
	)
	shortfall = max(flt(free_band.from_value) - eligible_net_total, 0)
	return {
		"free_delivery_above": flt(flt(free_band.from_value) / conversion_rate, 2),
		"free_delivery_shortfall": flt(shortfall / conversion_rate, 2),
	}
