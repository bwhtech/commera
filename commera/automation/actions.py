"""Commera custom actions registered with Frappe's automation_engine."""

from typing import ClassVar

import frappe
from frappe import _
from frappe.automation_engine.actions.base import AutomationAction, AutomationParamError

from commera.abandoned_checkout.recovery import (
	AUDIENCE_ANYONE,
	AUDIENCE_SUBSCRIBERS,
	VALID_AUDIENCES,
	get_suppression_reason,
)
from commera.abandoned_checkout.tracker import ABANDONED_CHECKOUT_DOCTYPE


class SendAbandonedCheckoutEmail(AutomationAction):
	action_type = "SendAbandonedCheckoutEmail"
	label = "Send Abandoned Checkout Email"
	description = "Send a localized recovery email with live stock and eligibility checks."
	applicable_doctypes: ClassVar[list] = [ABANDONED_CHECKOUT_DOCTYPE]
	# Reaches outside the database: Frappe marks effects delivered so crashes never double-send.
	transactional = False
	required_permission: ClassVar[str | None] = "write"
	output_schema: ClassVar[dict] = {
		"status": {"fieldtype": "Data"},
		"recipient": {"fieldtype": "Data"},
		"suppression_reason": {"fieldtype": "Data"},
	}
	params_schema: ClassVar[list] = [
		{
			"fieldname": "audience",
			"label": "Send to",
			"fieldtype": "Select",
			"options": f"{AUDIENCE_SUBSCRIBERS}\n{AUDIENCE_ANYONE}",
			"default": AUDIENCE_SUBSCRIBERS,
			"reqd": 1,
		},
		{
			"fieldname": "email_template",
			"label": "Email Template Override",
			"fieldtype": "Link",
			"options": "Email Template",
			"description": "Leave empty to use the template configured in Settings → Emails.",
		},
	]

	def validate(self, params: dict, doctype: str):
		if doctype and doctype != ABANDONED_CHECKOUT_DOCTYPE:
			raise AutomationParamError(
				_("{0} must target {1}.").format(self.label, ABANDONED_CHECKOUT_DOCTYPE),
				fieldname="target",
			)
		audience = params.get("audience") or AUDIENCE_SUBSCRIBERS
		if audience not in VALID_AUDIENCES:
			raise AutomationParamError(_("Choose Email Subscribers or Anyone."), fieldname="audience")
		template = params.get("email_template")
		if template and not frappe.db.exists("Email Template", template):
			raise AutomationParamError(
				_("Unknown Email Template: {0}").format(template), fieldname="email_template"
			)

	def execute(self, doc, params: dict, context: dict):
		from commera.notifications import send_abandoned_checkout_email

		if not doc or doc.doctype != ABANDONED_CHECKOUT_DOCTYPE:
			raise AutomationParamError(_("{0} requires an abandoned checkout.").format(self.label))

		audience = params.get("audience") or AUDIENCE_SUBSCRIBERS
		email_template = params.get("email_template") or None

		if frappe.flags.get("in_automation_trial"):
			reason = get_suppression_reason(doc, audience=audience)
			if reason:
				return {
					"detail": _("Would suppress: {0}").format(reason),
					"status": "Suppressed",
					"suppression_reason": reason,
				}
			return {
				"detail": _("Would email {0}").format(doc.email),
				"status": "Sent",
				"recipient": doc.email,
			}

		result = send_abandoned_checkout_email(doc, audience=audience, email_template=email_template)
		if result["status"] == "Suppressed":
			return {
				"detail": _("Suppressed: {0}").format(result["reason"]),
				"status": "Suppressed",
				"recipient": doc.email,
				"suppression_reason": result["reason"],
			}
		return {
			"detail": _("Sent recovery email to {0}").format(doc.email),
			"status": "Sent",
			"recipient": doc.email,
		}
