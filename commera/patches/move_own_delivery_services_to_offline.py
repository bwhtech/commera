import frappe
from frappe.utils.data import flt

from commera.api.admin.shipping_rates import (
	CALCULATE_BASED_ON,
	RULE_DOCTYPE,
	get_rule_rows,
	get_store_rule_name,
	new_store_rule,
)
from commera.shipping.pricing import get_enabled_services
from commera.shipping.providers import get_offline_profile

FLAT_ROWS_NOT_ADDED_TITLE = "Offline delivery option rule rows not added"


def execute():
	offline_profile = get_offline_profile()
	services_in_rule = {row.shipping_service for row in get_rule_rows(get_store_rule_name())}
	flat_charges = {}

	for service in frappe.get_all(
		"Shipping Service", fields=["name", "provider", "service_code", "backup_charge"]
	):
		if not service.provider:
			frappe.db.set_value(
				"Shipping Service", service.name, "provider", offline_profile, update_modified=False
			)
			if service.name not in services_in_rule and flt(service.backup_charge) > 0:
				flat_charges[service.name] = flt(service.backup_charge)
		elif service.service_code:
			# Before courier choice, a carrier service quoted and booked exactly its own service code.
			frappe.db.set_value(
				"Shipping Service", service.name, "courier_choice", "One courier", update_modified=False
			)

	if flat_charges:
		add_flat_rows(flat_charges)
	get_enabled_services.clear_cache()


def add_flat_rows(flat_charges: dict[str, float]):
	"""Each own-delivery option charged its backup charge; one row from the first rupee keeps that price."""
	rule_name = get_store_rule_name()
	try:
		rule = frappe.get_doc(RULE_DOCTYPE, rule_name) if rule_name else new_store_rule("Delivery options")
	except frappe.ValidationError:
		# No store company or freight account yet: the backup charge keeps pricing these options.
		frappe.log_error(title=FLAT_ROWS_NOT_ADDED_TITLE)
		return

	if rule.calculate_based_on != CALCULATE_BASED_ON:
		frappe.log_error(
			title=FLAT_ROWS_NOT_ADDED_TITLE, message=f"{rule.name} is based on {rule.calculate_based_on}"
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
