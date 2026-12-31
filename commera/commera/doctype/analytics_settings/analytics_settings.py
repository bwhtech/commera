# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.data import cint, cstr


class AnalyticsSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from commera.commera.doctype.custom_tracking_script.custom_tracking_script import (
			CustomTrackingScript,
		)

		custom_tracking_scripts: DF.Table[CustomTrackingScript]
		enable_facebook: DF.Check
		enable_first_party: DF.Check
		enable_ga4: DF.Check
		fb_access_token: DF.Password | None
		fb_pixel_id: DF.Data | None
		ga4_measurement_id: DF.Data | None
		ga4_property_id: DF.Data | None
		ga4_service_account_json: DF.Password | None
	# end: auto-generated types

	def validate(self):
		self.validate_provider_ids()

	def validate_provider_ids(self):
		providers = (
			("enable_ga4", "ga4_measurement_id", _("Measurement ID"), "GA4"),
			("enable_facebook", "fb_pixel_id", _("Pixel ID"), "Meta"),
		)
		stored = self.get_doc_before_save()
		for enabled_field, id_field, id_label, provider in providers:
			if not is_missing_id(self, enabled_field, id_field):
				continue
			# A store already on without its ID must still be able to save its other settings.
			if stored and is_missing_id(stored, enabled_field, id_field):
				continue
			frappe.throw(_("Fill in {0} before enabling {1}").format(id_label, provider))


def is_missing_id(settings, enabled_field, id_field):
	return cint(settings.get(enabled_field)) and not cstr(settings.get(id_field)).strip()
