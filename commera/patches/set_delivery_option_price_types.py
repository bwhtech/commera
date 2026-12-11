import frappe
from frappe.utils.data import flt

from commera.api.admin.shipping_rates import (
	CALCULATE_BASED_ON,
	RULE_DOCTYPE,
	get_bands_by_option,
	get_store_rule_name,
	new_store_rule,
)
from commera.shipping.pricing import get_enabled_services

FLAT_STEPS_NOT_ADDED_TITLE = "Flat delivery option price steps not added"


def execute():
	options_with_bands = set(get_bands_by_option(get_store_rule_name()))
	flat_charges = {}

	for service in frappe.get_all("Shipping Service", fields=["name", "provider", "backup_charge"]):
		if service.name in options_with_bands:
			values = {"price_type": "Order value", "courier_choice": "One courier"}
		elif service.provider:
			values = {"price_type": "Live", "courier_choice": "One courier"}
		else:
			values = {"price_type": "Flat"}
			if flt(service.backup_charge) > 0:
				flat_charges[service.name] = flt(service.backup_charge)
		frappe.db.set_value("Shipping Service", service.name, values, update_modified=False)

	if flat_charges:
		add_flat_bands(flat_charges)
	get_enabled_services.clear_cache()


def add_flat_bands(flat_charges: dict[str, float]):
	"""Each flat option charges its backup charge from the first rupee, as one band, so its price stays the same."""
	rule_name = get_store_rule_name()
	try:
		rule = frappe.get_doc(RULE_DOCTYPE, rule_name) if rule_name else new_store_rule("Delivery options")
	except frappe.ValidationError:
		# No store company or freight account yet: the backup charge keeps pricing these options.
		frappe.log_error(title=FLAT_STEPS_NOT_ADDED_TITLE)
		return

	if rule.calculate_based_on != CALCULATE_BASED_ON:
		frappe.log_error(
			title=FLAT_STEPS_NOT_ADDED_TITLE, message=f"{rule.name} is based on {rule.calculate_based_on}"
		)
		return

	for shipping_service, charge in flat_charges.items():
		rule.append(
			"conditions",
			{"shipping_service": shipping_service, "from_value": 0, "to_value": 0, "shipping_amount": charge},
		)
	rule.flags.ignore_permissions = True
	rule.save()

	if rule.name != rule_name:
		frappe.db.set_single_value("Commera Settings", "shipping_rule", rule.name)
