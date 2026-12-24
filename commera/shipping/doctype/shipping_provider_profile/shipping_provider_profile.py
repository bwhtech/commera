# Copyright (c) 2026, Build With Hussain and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from commera.shipping.base_class import ShippingProviderBase
from commera.shipping.cache import clear_rates_cache
from commera.shipping.providers import get_available_shipping_providers, get_provider, get_provider_class
from commera.storefront_cache import bump_shop

PROVIDER_FIELD = "custom_shipping_provider"


class ShippingProviderProfile(Document):
	def validate(self):
		if self.enabled:
			get_provider_class(self.provider_settings)

	def on_update(self):
		get_available_shipping_providers.clear_cache()
		clear_rates_cache(self.name)
		bump_shop()

	def after_rename(self, old, new, merge=False):
		# Rename updates Link fields only: Quotation and Sales Order hold the name in a Data field.
		for doctype in frappe.get_all(
			"Custom Field", filters={"fieldname": PROVIDER_FIELD, "fieldtype": "Data"}, pluck="dt"
		):
			table = frappe.qb.DocType(doctype)
			frappe.qb.update(table).set(table[PROVIDER_FIELD], new).where(table[PROVIDER_FIELD] == old).run()
		shipment = frappe.qb.DocType("Shipment")
		(
			frappe.qb.update(shipment)
			.set(shipment.service_provider, new)
			.where((shipment[PROVIDER_FIELD] == new) & (shipment.service_provider == old))
		).run()
		get_available_shipping_providers.clear_cache()
		clear_rates_cache(old)

	def on_trash(self):
		get_available_shipping_providers.clear_cache()
		clear_rates_cache(self.name)
		bump_shop()

	def get_controller(self) -> ShippingProviderBase:
		return get_provider(self.name)
