# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

from bwh_payments_core.connectors.mpesa.gateway import MpesaGateway
from frappe.model.document import Document


class MpesaGatewaySettings(Document, MpesaGateway):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		business_shortcode: DF.Data
		callback_url: DF.Data | None
		consumer_key: DF.Data
		consumer_secret: DF.Password
		enabled: DF.Check
		online_passkey: DF.Password
		success_url: DF.Data | None
		test_mode: DF.Check
		till_number: DF.Data | None
		transaction_type: DF.Literal["Pay Bill", "Buy Goods"]
		webhook_secret: DF.Password | None
	# end: auto-generated types
