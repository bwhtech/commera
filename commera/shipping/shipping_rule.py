from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import flt


class StoreShippingRule:
	def apply(self, doc):
		"""Same calculation as ERPNext ShippingRule.apply without loading full Address docs twice."""
		from commera.gift_cards.checkout import (
			get_shippable_base_net_total,
			get_shippable_net_weight,
			has_gift_card_items,
			is_digital_only_doc,
		)

		if is_digital_only_doc(doc):
			return

		if self.countries:
			self.validate_countries(doc)

		shipping_amount = 0.0
		if self.calculate_based_on == "Net Total":
			net_total = (
				get_shippable_base_net_total(doc) if has_gift_card_items(doc) else self.get_net_total(doc)
			)
			shipping_amount = self.get_shipping_amount_from_rules(net_total)
		elif self.calculate_based_on == "Net Weight":
			weight = get_shippable_net_weight(doc) if has_gift_card_items(doc) else doc.total_net_weight
			shipping_amount = self.get_shipping_amount_from_rules(weight)
		elif self.calculate_based_on == "Fixed":
			shipping_amount = self.shipping_amount

		if doc.currency != doc.company_currency:
			shipping_amount = flt(shipping_amount / (flt(doc.conversion_rate) or 1.0), 2)

		self.add_shipping_rule_to_tax_table(doc, shipping_amount)

	def get_net_total(self, doc):
		# ERPNext 16 has no such method: its apply() reads the document's net total.
		get_net_total = getattr(super(), "get_net_total", None)
		return get_net_total(doc) if get_net_total else doc.base_net_total

	def validate_countries(self, doc):
		if not self.countries:
			return
		address_name = _get_shipping_address_name(doc)
		if not address_name:
			return
		shipping_country = frappe.get_cached_value("Address", address_name, "country")
		if not shipping_country:
			frappe.throw(
				_("Shipping Address does not have country, which is required for this Shipping Rule")
			)
		if shipping_country not in [d.country for d in self.countries]:
			frappe.throw(
				_("Shipping rule not applicable for country {0} in Shipping Address").format(shipping_country)
			)

	def validate_from_to_values(self):
		if self.calculate_based_on == "Fixed":
			return super().validate_from_to_values()

		for conditions in self.get_conditions_by_option():
			with self.scoped_to(conditions):
				super().validate_from_to_values()

	def validate_overlapping_shipping_rule_conditions(self):
		for conditions in self.get_conditions_by_option():
			with self.scoped_to(conditions):
				super().validate_overlapping_shipping_rule_conditions()

	def get_conditions_by_option(self) -> list[list]:
		conditions_by_option = {}
		for condition in self.get("conditions"):
			conditions_by_option.setdefault(condition.get("shipping_service"), []).append(condition)
		return list(conditions_by_option.values())

	@contextmanager
	def scoped_to(self, conditions: list):
		all_conditions = self.conditions
		self.conditions = conditions
		try:
			yield
		finally:
			self.conditions = all_conditions


def _get_shipping_address_name(doc) -> str | None:
	for fieldname in ("shipping_address_name", "shipping_address"):
		field = doc.meta.get_field(fieldname)
		if field and field.fieldtype == "Link" and doc.get(fieldname):
			return doc.get(fieldname)
	return None
