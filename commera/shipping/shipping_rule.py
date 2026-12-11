from contextlib import contextmanager

from erpnext.accounts.doctype.shipping_rule.shipping_rule import ShippingRule


class StoreShippingRule(ShippingRule):
	# The store rule holds every delivery option's price steps, so steps only clash within one option.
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
