# Copyright (c) 2026, Build With Hussain and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from commera.shipping.base_class import RateRequest, ShippingProviderBase


class OfflineShippingSettings(Document, ShippingProviderBase):
	label = "Offline"
	blurb = "You or a local courier deliver it. Priced only by the store's shipping rule."

	def get_rates(self, request: RateRequest) -> list[dict]:
		return []
