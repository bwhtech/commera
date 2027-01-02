# Copyright (c) 2026, Build With Hussain and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.data import cstr, flt

from commera.shipping.pricing import get_enabled_services, picks_courier_from_quotes
from commera.shipping.providers import get_offline_profile, is_offline_provider
from commera.storefront.cache import bump_shop


class ShippingService(Document):
	def before_validate(self):
		if not self.provider:
			self.provider = get_offline_profile()

	def validate(self):
		if is_offline_provider(self.provider):
			self.service_code = None
		self.validate_bookable()

	def validate_bookable(self):
		if not self.enabled or is_offline_provider(self.provider):
			return
		if not self.service_code and not picks_courier_from_quotes(self):
			frappe.throw(
				_(
					"Set a Service Code on {0} before enabling it — a label cannot be booked without one."
				).format(frappe.bold(self.title))
			)
		if not frappe.get_cached_value("Shipping Provider Profile", self.provider, "enabled"):
			frappe.throw(
				_("Shipping Provider Profile {0} is disabled, so {1} cannot be offered at checkout.").format(
					frappe.bold(self.provider), frappe.bold(self.title)
				)
			)

	def on_update(self):
		get_enabled_services.clear_cache()
		# Cached shop data lists the store's delivery options.
		bump_shop()

	def on_trash(self):
		get_enabled_services.clear_cache()
		bump_shop()


@frappe.whitelist(methods=["POST"])
def create_shipping_services(provider: str, selections: list | str, default_rate: float = 0) -> list[str]:
	frappe.only_for("System Manager")
	selections = frappe.parse_json(selections)
	if not selections:
		frappe.throw(_("Select at least one carrier service to import."))

	existing_codes = {
		service.service_code
		for service in frappe.get_all(
			"Shipping Service", filters={"provider": provider}, fields=["service_code"]
		)
	}
	used_titles = set(frappe.get_all("Shipping Service", pluck="title"))

	created, skipped = [], []
	for selection in selections:
		service_code = cstr(selection.get("service_code"))
		service_name = cstr(selection.get("service_name")) or service_code
		carrier = cstr(selection.get("carrier"))
		if not service_code:
			continue
		if service_code in existing_codes:
			skipped.append(service_name)
			continue

		title = get_unique_title(service_name, carrier, used_titles)
		service = frappe.get_doc(
			{
				"doctype": "Shipping Service",
				"enabled": 1,
				"title": title,
				"provider": provider,
				"service_code": service_code,
				"courier_choice": "One courier",
				"carrier": carrier,
				"backup_charge": flt(default_rate),
			}
		).insert()

		existing_codes.add(service_code)
		used_titles.add(title)
		created.append(service.name)

	if skipped:
		frappe.msgprint(
			_("Skipped {0} service(s) already imported: {1}").format(len(skipped), ", ".join(skipped)),
			indicator="orange",
		)
	return created


def get_unique_title(service_name: str, carrier: str, used_titles: set) -> str:
	if service_name not in used_titles:
		return service_name

	with_carrier = f"{service_name} ({carrier})" if carrier else service_name
	if with_carrier not in used_titles:
		return with_carrier

	counter = 2
	while f"{with_carrier} {counter}" in used_titles:
		counter += 1
	return f"{with_carrier} {counter}"
