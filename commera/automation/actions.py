"""Commera custom actions registered with Frappe's automation_engine."""

import html
import re
from html.parser import HTMLParser
from typing import ClassVar
from urllib.parse import urlsplit

import frappe
from frappe import _
from frappe.automation_engine.actions.base import (
	AutomationAction,
	AutomationParamError,
	render_context,
	render_value,
)
from frappe.translate import print_language
from frappe.utils import add_days, cint, cstr, flt, now_datetime, sanitize_html, today, validate_email_address

from commera.abandoned_checkout.recovery import (
	AUDIENCE_ANYONE,
	AUDIENCE_SUBSCRIBERS,
	VALID_AUDIENCES,
	get_suppression_reason,
	get_unsubscribe_url,
	is_email_subscribed,
	is_recovery_unsubscribed,
)
from commera.abandoned_checkout.tracker import ABANDONED_CHECKOUT_DOCTYPE
from commera.automation.compat import has_role_permission, render_flow_template
from commera.discounts.codes import generate_codes, normalize_code, validate_code_count
from commera.order_access import get_order_email_origin

STORE_EMAIL_DOCTYPES = [
	"Sales Order",
	"Customer",
	"Quotation",
	"Commera Abandoned Checkout",
	"Product Review",
	"OOS Notify Subscription",
	"Commera Gift Card",
]
CUSTOMER_GROUP_DOCTYPES = ["Customer", "Sales Order", "Quotation"]


class SendAbandonedCheckoutEmail(AutomationAction):
	action_type = "SendAbandonedCheckoutEmail"
	label = "Send abandoned checkout email"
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
			"label": "Email template (optional)",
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


STORE_EMAIL_OUTPUT_SCHEMA: dict = {
	"status": {"fieldtype": "Data"},
	"recipient": {"fieldtype": "Data"},
	"subject": {"fieldtype": "Data"},
}


class SendStoreEmail(AutomationAction):
	action_type = "SendStoreEmail"
	label = "Send store email"
	description = "Send a branded, localized email to the shopper linked to this record."
	applicable_doctypes: ClassVar[list] = STORE_EMAIL_DOCTYPES
	transactional = False
	required_permission: ClassVar[str | None] = "read"
	output_schema: ClassVar[dict] = STORE_EMAIL_OUTPUT_SCHEMA
	params_schema: ClassVar[list] = [
		{
			"fieldname": "subject",
			"label": "Subject",
			"fieldtype": "Data",
			"reqd": 1,
		},
		{
			"fieldname": "heading",
			"label": "Heading",
			"fieldtype": "Data",
		},
		{
			"fieldname": "message",
			"label": "Message",
			"fieldtype": "Text Editor",
		},
		{
			"fieldname": "button_label",
			"label": "Button label",
			"fieldtype": "Data",
		},
		{
			"fieldname": "button_url",
			"label": "Button URL",
			"fieldtype": "Data",
			"description": "Use a storefront path like /products or an https:// link.",
		},
		{
			"fieldname": "audience",
			"label": "Audience",
			"fieldtype": "Select",
			"options": f"{AUDIENCE_ANYONE}\n{AUDIENCE_SUBSCRIBERS}",
			"description": "Use Email Subscribers for promotional emails to check consent and add an unsubscribe link.",
		},
		{
			"fieldname": "recipient_email",
			"label": "Send to a different email (optional)",
			"fieldtype": "Data",
			"description": "Leave empty to email the shopper on this record.",
		},
	]

	def validate(self, params: dict, doctype: str):
		validate_store_email_doctype(self.label, doctype)
		validate_store_email_audience(params)
		if not cstr(params.get("subject")).strip():
			raise AutomationParamError(_("Write a subject."), fieldname="subject")
		raw_url = cstr(params.get("button_url")).strip()
		if raw_url and "{{" not in raw_url:
			validate_button_url(raw_url)

	def execute(self, doc, params: dict, context: dict):
		return execute_store_email(self.label, doc, params, context, render_store_email)


class SendStoreEmailTemplate(AutomationAction):
	action_type = "SendStoreEmailTemplate"
	label = "Send email template"
	description = "Send a saved email template to the shopper in their language."
	applicable_doctypes: ClassVar[list] = STORE_EMAIL_DOCTYPES
	transactional = False
	required_permission: ClassVar[str | None] = "read"
	output_schema: ClassVar[dict] = STORE_EMAIL_OUTPUT_SCHEMA
	params_schema: ClassVar[list] = [
		{
			"fieldname": "email_template",
			"label": "Email template",
			"fieldtype": "Link",
			"options": "Email Template",
			"reqd": 1,
		},
		{
			"fieldname": "audience",
			"label": "Audience",
			"fieldtype": "Select",
			"options": f"{AUDIENCE_ANYONE}\n{AUDIENCE_SUBSCRIBERS}",
			"description": "Use Email Subscribers for promotional emails to check consent and add an unsubscribe link.",
		},
		{
			"fieldname": "recipient_email",
			"label": "Send to a different email (optional)",
			"fieldtype": "Data",
			"description": "Leave empty to email the shopper on this record.",
		},
	]

	def permitted(self, doctype: str | None, user: str | None = None) -> bool:
		return super().permitted(doctype, user) and has_role_permission("Email Template", "read", user)

	def check_permission(self, params: dict, doctype: str | None, user: str | None = None):
		super().check_permission(params, doctype, user)
		if not has_role_permission("Email Template", "read", user):
			raise AutomationParamError(
				_("You do not have read permission on Email Template."),
				fieldname="email_template",
			)
		template = cstr((params or {}).get("email_template")).strip()
		if (
			template
			and frappe.db.exists("Email Template", template)
			and not frappe.has_permission("Email Template", ptype="read", doc=template, user=user)
		):
			raise AutomationParamError(
				_("You do not have read permission on Email Template."),
				fieldname="email_template",
			)

	def validate(self, params: dict, doctype: str):
		validate_store_email_doctype(self.label, doctype)
		validate_store_email_audience(params)
		template = cstr(params.get("email_template")).strip()
		if not template:
			raise AutomationParamError(_("Pick an email template."), fieldname="email_template")
		if not frappe.db.exists("Email Template", template):
			raise AutomationParamError(
				_("Unknown email template: {0}").format(template), fieldname="email_template"
			)
		if not frappe.has_permission("Email Template", ptype="read", doc=template):
			raise AutomationParamError(
				_("You do not have read permission on Email Template."), fieldname="email_template"
			)

	def execute(self, doc, params: dict, context: dict):
		return execute_store_email(self.label, doc, params, context, render_store_email_template)


class SendQuoteReminder(AutomationAction):
	action_type = "SendQuoteReminder"
	label = "Send wholesale quote reminder"
	description = "Email the buyer a link to their wholesale quote, only while they can still pay it."
	applicable_doctypes: ClassVar[list] = ["Quotation"]
	transactional = False
	required_permission: ClassVar[str | None] = "read"
	output_schema: ClassVar[dict] = STORE_EMAIL_OUTPUT_SCHEMA
	params_schema: ClassVar[list] = [
		{"fieldname": "subject", "label": "Subject", "fieldtype": "Data", "reqd": 1},
		{"fieldname": "heading", "label": "Heading", "fieldtype": "Data"},
		{"fieldname": "message", "label": "Message", "fieldtype": "Text Editor"},
		{
			"fieldname": "button_label",
			"label": "Button label",
			"fieldtype": "Data",
			"description": "Leave empty to use Review quote in the buyer's language.",
		},
	]

	def validate(self, params: dict, doctype: str):
		if doctype and doctype != "Quotation":
			raise AutomationParamError(
				_("{0} is not supported on {1}.").format(self.label, doctype), fieldname="target"
			)
		if not cstr(params.get("subject")).strip():
			raise AutomationParamError(_("Write a subject."), fieldname="subject")

	def execute(self, doc, params: dict, context: dict):
		from commera.b2b.quote_reminders import get_reminder_block_reason

		if not doc or doc.doctype != "Quotation":
			raise AutomationParamError(_("{0} requires a supported store record.").format(self.label))
		if not frappe.flags.get("in_automation_trial"):
			# Lock the quote so it cannot be paid, revised or declined between this check and the email.
			doc = frappe.get_doc("Quotation", doc.name, for_update=True)
		if reason := get_reminder_block_reason(doc):
			return {
				"detail": _("Skipped: {0}").format(reason),
				"status": "Skipped",
				"recipient": "",
				"subject": "",
			}
		# The buyer and the link always come from the quote, never from the step.
		copy = {field: params.get(field) for field in ("subject", "heading", "message", "button_label")}
		return execute_store_email(self.label, doc, copy, context, render_quote_reminder)


def validate_store_email_doctype(label: str, doctype: str):
	if doctype and doctype not in STORE_EMAIL_DOCTYPES:
		raise AutomationParamError(
			_("{0} is not supported on {1}.").format(label, doctype),
			fieldname="target",
		)


def validate_store_email_audience(params: dict):
	audience = cstr((params or {}).get("audience")).strip()
	if audience and audience not in VALID_AUDIENCES:
		raise AutomationParamError(_("Choose Email Subscribers or Anyone."), fieldname="audience")


def execute_store_email(label: str, doc, params: dict, context: dict, render_fn):
	from frappe.email.doctype.email_account.email_account import EmailAccount

	from commera.notifications import EMAIL_WRAPPER, get_brand_context

	if not doc or doc.doctype not in STORE_EMAIL_DOCTYPES:
		raise AutomationParamError(_("{0} requires a supported store record.").format(label))

	recipient = resolve_store_email_recipient(doc, params, context)
	if not recipient:
		return {
			"detail": _("Skipped: no shopper email found"),
			"status": "Skipped",
			"recipient": "",
			"subject": "",
		}

	is_marketing = cstr((params or {}).get("audience")).strip() == AUDIENCE_SUBSCRIBERS
	if is_marketing and (is_recovery_unsubscribed(recipient) or not is_email_subscribed(recipient)):
		return {
			"detail": _("Skipped: shopper is not subscribed to email marketing"),
			"status": "Skipped",
			"recipient": recipient,
			"subject": "",
		}

	language = resolve_store_email_language(doc)
	unsubscribe_url = get_unsubscribe_url(recipient, language) if is_marketing else ""
	with print_language(language):
		subject, email_kwargs = render_fn(
			doc, params, context, get_brand_context(), unsubscribe_url=unsubscribe_url
		)

	if frappe.flags.get("in_automation_trial"):
		return {
			"detail": _("Would email {0}: {1}").format(recipient, subject),
			"status": "Sent",
			"recipient": recipient,
			"subject": subject,
		}

	if not frappe.flags.mute_emails and not EmailAccount.find_outgoing():
		return {
			"detail": _("Skipped: no outgoing email account configured"),
			"status": "Skipped",
			"recipient": recipient,
			"subject": subject,
		}

	frappe.sendmail(
		recipients=[recipient],
		subject=subject,
		wrapper=EMAIL_WRAPPER,
		add_css=False,
		add_unsubscribe_link=False,
		reference_doctype=doc.doctype,
		reference_name=doc.name,
		**email_kwargs,
	)
	return {
		"detail": _("Sent store email to {0}").format(recipient),
		"status": "Sent",
		"recipient": recipient,
		"subject": subject,
	}


class GenerateDiscountCode(AutomationAction):
	action_type = "GenerateDiscountCode"
	label = "Generate discount code"
	description = "Create a single-use code for a Commera Discount so later steps can email it."
	applicable_doctypes: ClassVar[list | None] = None
	transactional = True
	required_permission: ClassVar[str | None] = "read"
	output_schema: ClassVar[dict] = {
		"code": {"fieldtype": "Data"},
		"discount_code": {"doctype": "Commera Discount Code"},
		"discount": {"doctype": "Commera Discount"},
	}
	params_schema: ClassVar[list] = [
		{
			"fieldname": "discount",
			"label": "Discount",
			"fieldtype": "Link",
			"options": "Commera Discount",
			"link_filters": {"method": "Code"},
			"reqd": 1,
		},
		{
			"fieldname": "prefix",
			"label": "Code prefix",
			"fieldtype": "Data",
			"description": "Optional prefix such as VIP- or COMEBACK-.",
		},
	]

	def permitted(self, doctype: str | None, user: str | None = None) -> bool:
		return super().permitted(doctype, user) and has_role_permission("Commera Discount", "write", user)

	def check_permission(self, params: dict, doctype: str | None, user: str | None = None):
		super().check_permission(params, doctype, user)
		if not has_role_permission("Commera Discount", "write", user):
			raise AutomationParamError(
				_("You do not have write permission on Commera Discount."),
				fieldname="discount",
			)
		discount_name = cstr((params or {}).get("discount")).strip()
		if (
			discount_name
			and frappe.db.exists("Commera Discount", discount_name)
			and not frappe.has_permission("Commera Discount", ptype="write", doc=discount_name, user=user)
		):
			raise AutomationParamError(
				_("You do not have write permission on Commera Discount."),
				fieldname="discount",
			)

	def validate(self, params: dict, doctype: str):
		discount_name = cstr(params.get("discount")).strip()
		if not discount_name:
			raise AutomationParamError(_("Pick a Commera Discount."), fieldname="discount")
		method = frappe.db.get_value("Commera Discount", discount_name, "method")
		if not method:
			raise AutomationParamError(
				_("Unknown Commera Discount: {0}").format(discount_name), fieldname="discount"
			)
		if method != "Code":
			raise AutomationParamError(
				_("Discount {0} must use the Code method.").format(discount_name), fieldname="discount"
			)
		prefix = cstr(params.get("prefix")).strip()
		if prefix and "{{" not in prefix:
			try:
				validate_code_count(1, prefix)
			except frappe.ValidationError as error:
				raise AutomationParamError(str(error), fieldname="prefix") from error

	def output_doctype(self, params: dict) -> str | None:
		return "Commera Discount Code"

	def execute(self, doc, params: dict, context: dict):
		discount_name = cstr(params.get("discount")).strip()
		discount = frappe.get_doc("Commera Discount", discount_name)
		if not frappe.has_permission("Commera Discount", ptype="write", doc=discount):
			frappe.throw(_("You do not have permission to generate discount codes."), frappe.PermissionError)
		if discount.method != "Code":
			raise AutomationParamError(
				_("Discount {0} must use the Code method.").format(discount_name), fieldname="discount"
			)

		prefix = normalize_code(render_value(cstr(params.get("prefix")).strip(), doc, context))
		if frappe.flags.get("in_automation_trial"):
			validate_code_count(1, prefix)
			preview = f"{prefix}PREVIEW1"
			return {
				"detail": _("Would generate code {0}").format(preview),
				"code": preview,
				"discount_code": preview,
				"discount": discount.name,
			}

		code = generate_codes(discount.name, count=1, prefix=prefix)[0]
		return {
			"detail": _("Generated code {0}").format(code),
			"code": code,
			"discount_code": code,
			"discount": discount.name,
		}


class IssueGiftCard(AutomationAction):
	action_type = "IssueGiftCard"
	label = "Issue gift card"
	description = "Issue a gift card automatically and optionally email it to the customer or recipient."
	applicable_doctypes: ClassVar[list | None] = None
	# Can send external email and post GL liability: mark effects delivered to prevent double-issue.
	transactional = False
	required_permission: ClassVar[str | None] = "read"
	output_schema: ClassVar[dict] = {
		"gift_card": {"doctype": "Commera Gift Card"},
		"masked_code": {"fieldtype": "Data"},
		"balance": {"fieldtype": "Currency"},
		"currency": {"fieldtype": "Data"},
		"expires_on": {"fieldtype": "Date"},
	}
	params_schema: ClassVar[list] = [
		{
			"fieldname": "initial_value",
			"label": "Initial value",
			"fieldtype": "Currency",
			"reqd": 1,
			"templatable": True,
		},
		{
			"fieldname": "currency",
			"label": "Currency (optional)",
			"fieldtype": "Link",
			"options": "Currency",
			"description": "Leave empty to use the store currency.",
			"templatable": True,
		},
		{
			"fieldname": "customer",
			"label": "Customer (optional)",
			"fieldtype": "Link",
			"options": "Customer",
			"description": "Leave empty to use the Customer linked to this record.",
			"templatable": True,
		},
		{
			"fieldname": "recipient_email",
			"label": "Recipient email (optional)",
			"fieldtype": "Data",
			"templatable": True,
		},
		{
			"fieldname": "recipient_name",
			"label": "Recipient name (optional)",
			"fieldtype": "Data",
			"templatable": True,
		},
		{
			"fieldname": "recipient_message",
			"label": "Recipient message (optional)",
			"fieldtype": "Small Text",
			"templatable": True,
		},
		{
			"fieldname": "expiry_days",
			"label": "Expiry days (optional)",
			"fieldtype": "Int",
			"description": "Leave empty to use the store's default gift card expiry policy.",
			"templatable": True,
		},
		{
			"fieldname": "send_email",
			"label": "Send gift card email",
			"fieldtype": "Check",
			"default": 0,
		},
		{
			"fieldname": "note",
			"label": "Note (optional)",
			"fieldtype": "Small Text",
			"templatable": True,
		},
	]

	def permitted(self, doctype: str | None, user: str | None = None) -> bool:
		return super().permitted(doctype, user) and has_role_permission("Commera Gift Card", "create", user)

	def check_permission(self, params: dict, doctype: str | None, user: str | None = None):
		super().check_permission(params, doctype, user)
		if not has_role_permission("Commera Gift Card", "create", user):
			raise AutomationParamError(
				_("You do not have create permission on Commera Gift Card."),
				fieldname="initial_value",
			)

	def validate(self, params: dict, doctype: str):
		raw_value = params.get("initial_value")
		if raw_value in (None, ""):
			raise AutomationParamError(
				_("Initial value must be greater than zero."), fieldname="initial_value"
			)
		if not is_template_value(raw_value) and flt(raw_value, 2) <= 0:
			raise AutomationParamError(
				_("Initial value must be greater than zero."), fieldname="initial_value"
			)

		currency = cstr(params.get("currency")).strip()
		if currency and not is_template_value(currency) and not frappe.db.exists("Currency", currency):
			raise AutomationParamError(_("Unknown Currency: {0}").format(currency), fieldname="currency")

		customer = cstr(params.get("customer")).strip()
		if customer and not is_template_value(customer) and not frappe.db.exists("Customer", customer):
			raise AutomationParamError(_("Unknown Customer: {0}").format(customer), fieldname="customer")

		recipient_email = cstr(params.get("recipient_email")).strip()
		if (
			recipient_email
			and not is_template_value(recipient_email)
			and not validate_email_address(recipient_email)
		):
			raise AutomationParamError(
				_("Enter a valid recipient email address."), fieldname="recipient_email"
			)

		raw_expiry_days = params.get("expiry_days")
		if raw_expiry_days not in (None, "") and not is_template_value(raw_expiry_days):
			parse_non_negative_expiry_days(raw_expiry_days)

	def output_doctype(self, params: dict) -> str | None:
		return "Commera Gift Card"

	def execute(self, doc, params: dict, context: dict):
		from commera.gift_cards.accounting import SETTINGS_DOCTYPE
		from commera.gift_cards.emails import (
			EMAIL_ISSUED,
			EMAIL_RECEIVED,
			get_card_language,
			send_gift_card_email,
		)
		from commera.gift_cards.queries import GIFT_CARD_DOCTYPE
		from commera.gift_cards.service import issue_gift_card, resolve_expiry_date
		from commera.store_config import get_store_company, get_store_currency

		if not frappe.has_permission(GIFT_CARD_DOCTYPE, ptype="create"):
			frappe.throw(_("You do not have permission to issue gift cards."), frappe.PermissionError)

		resolved = resolve_issue_gift_card_inputs(doc, params, context)
		company = get_store_company()
		if not company:
			frappe.throw(_("Set a company in store settings before issuing gift cards."))
		currency = resolved["currency"] or get_store_currency(company)
		if not frappe.db.exists("Currency", currency):
			raise AutomationParamError(_("Unknown Currency: {0}").format(currency), fieldname="currency")

		expires_on = add_days(today(), resolved["expiry_days"]) if resolved["expiry_days"] > 0 else None
		if frappe.flags.get("in_automation_trial"):
			preview_expiry = expires_on or resolve_expiry_date(None, frappe.get_cached_doc(SETTINGS_DOCTYPE))
			preview_masked = "•••• •••• •••• 0000"
			return {
				"detail": _("Would issue gift card {0}").format(preview_masked),
				"gift_card": "GC-PREVIEW",
				"masked_code": preview_masked,
				"balance": resolved["amount"],
				"currency": currency,
				"expires_on": cstr(preview_expiry) if preview_expiry else "",
			}

		recipient_email = resolved["recipient_email"]
		purchaser_email = (
			None
			if recipient_email
			else resolve_gift_card_issue_email(
				doc, resolved["customer"], resolved["explicit_customer"], context
			)
		)
		sales_order = doc.name if doc and doc.doctype == "Sales Order" else None
		issued = issue_gift_card(
			initial_value=resolved["amount"],
			currency=currency,
			company=company,
			source="Automation",
			customer=resolved["customer"],
			purchaser_email=purchaser_email,
			expires_on=expires_on,
			note=resolved["note"] or None,
			send_to_recipient=1 if recipient_email else 0,
			recipient_name=resolved["recipient_name"] or None,
			recipient_email=recipient_email or None,
			recipient_message=resolved["recipient_message"] or None,
			sales_order=sales_order,
		)
		card_data = issued["gift_card"]

		if cint(params.get("send_email")):
			email_target = recipient_email or purchaser_email
			if email_target:
				from commera.gift_cards.emails import mark_notification_queued

				card_doc = frappe.get_doc(GIFT_CARD_DOCTYPE, card_data["name"])
				email_key = EMAIL_RECEIVED if recipient_email else EMAIL_ISSUED
				language = resolve_store_email_language(doc) if doc else get_card_language(card_doc)
				if send_gift_card_email(
					email_key,
					card_doc,
					email_target,
					include_secret_code=True,
					language=language,
					message_id=f"gc-auto:{email_key}:{card_doc.name}@{frappe.local.site}",
				):
					mark_notification_queued(card_doc)

		masked_code = card_data["masked_code"]
		return {
			"detail": _("Issued gift card {0}").format(masked_code),
			"gift_card": card_data["name"],
			"masked_code": masked_code,
			"balance": flt(card_data["balance"], 2),
			"currency": card_data["currency"],
			"expires_on": cstr(card_data["expires_on"]) if card_data.get("expires_on") else "",
		}


class SetCustomerGroup(AutomationAction):
	action_type = "SetCustomerGroup"
	label = "Set customer group"
	description = "Move the linked Customer into a Customer Group (such as VIP or Wholesale)."
	applicable_doctypes: ClassVar[list] = CUSTOMER_GROUP_DOCTYPES
	transactional = True
	required_permission: ClassVar[str | None] = "read"
	output_schema: ClassVar[dict] = {
		"customer": {"doctype": "Customer"},
		"customer_group": {"fieldtype": "Data"},
		"changed": {"fieldtype": "Check"},
	}
	params_schema: ClassVar[list] = [
		{
			"fieldname": "customer_group",
			"label": "Customer group",
			"fieldtype": "Link",
			"options": "Customer Group",
			"link_filters": {"is_group": 0},
			"reqd": 1,
		},
	]

	def permitted(self, doctype: str | None, user: str | None = None) -> bool:
		return super().permitted(doctype, user) and has_role_permission("Customer", "write", user)

	def check_permission(self, params: dict, doctype: str | None, user: str | None = None):
		super().check_permission(params, doctype, user)
		if not has_role_permission("Customer", "write", user):
			raise AutomationParamError(
				_("You do not have write permission on Customer."),
				fieldname="customer_group",
			)

	def validate(self, params: dict, doctype: str):
		if doctype and doctype not in CUSTOMER_GROUP_DOCTYPES:
			raise AutomationParamError(
				_("{0} is not supported on {1}.").format(self.label, doctype),
				fieldname="target",
			)
		group_name = cstr(params.get("customer_group")).strip()
		if not group_name:
			raise AutomationParamError(_("Pick a Customer Group."), fieldname="customer_group")
		row = frappe.db.get_value("Customer Group", group_name, ["name", "is_group"], as_dict=True)
		if not row:
			raise AutomationParamError(
				_("Unknown Customer Group: {0}").format(group_name), fieldname="customer_group"
			)
		if cint(row.is_group):
			raise AutomationParamError(
				_("Customer Group {0} cannot be a parent group node.").format(group_name),
				fieldname="customer_group",
			)

	def output_doctype(self, params: dict) -> str | None:
		return "Customer"

	def execute(self, doc, params: dict, context: dict):
		customer_name = resolve_customer_name(doc)
		if not customer_name:
			return {
				"detail": _("Skipped: no linked Customer"),
				"customer": "",
				"customer_group": "",
				"changed": 0,
			}

		target_group = cstr(params.get("customer_group")).strip()
		customer = frappe.get_doc("Customer", customer_name)
		frappe.has_permission("Customer", ptype="write", doc=customer, throw=True)
		if customer.customer_group == target_group:
			return {
				"detail": _("{0} is already in {1}").format(customer.name, target_group),
				"customer": customer.name,
				"customer_group": target_group,
				"changed": 0,
			}

		customer.customer_group = target_group
		customer.save()
		return {
			"detail": _("Moved {0} to {1}").format(customer.name, target_group),
			"customer": customer.name,
			"customer_group": target_group,
			"changed": 1,
		}


def is_template_value(value) -> bool:
	return isinstance(value, str) and "{{" in value


def parse_non_negative_expiry_days(raw_value) -> int:
	try:
		days = int(raw_value)
	except (TypeError, ValueError) as error:
		raise AutomationParamError(
			_("Expiry days must be a whole number."), fieldname="expiry_days"
		) from error
	if days < 0:
		raise AutomationParamError(_("Expiry days cannot be negative."), fieldname="expiry_days")
	return days


def resolve_issue_gift_card_inputs(doc, params: dict, context: dict) -> dict:
	raw_value = render_value(params.get("initial_value"), doc, context)
	amount = flt(raw_value, 2)
	if amount <= 0:
		raise AutomationParamError(_("Initial value must be greater than zero."), fieldname="initial_value")

	currency = cstr(render_value(cstr(params.get("currency")).strip(), doc, context)).strip()
	explicit_customer = cstr(render_value(cstr(params.get("customer")).strip(), doc, context)).strip()
	if explicit_customer and not frappe.db.exists("Customer", explicit_customer):
		raise AutomationParamError(_("Unknown Customer: {0}").format(explicit_customer), fieldname="customer")
	customer = explicit_customer or resolve_customer_name(doc)

	recipient_email = cstr(render_value(cstr(params.get("recipient_email")).strip(), doc, context)).strip()
	if recipient_email and not validate_email_address(recipient_email):
		raise AutomationParamError(_("Enter a valid recipient email address."), fieldname="recipient_email")

	raw_expiry_days = render_value(params.get("expiry_days"), doc, context)
	expiry_days = parse_non_negative_expiry_days(raw_expiry_days) if raw_expiry_days not in (None, "") else 0
	return {
		"amount": amount,
		"currency": currency,
		"customer": customer,
		"explicit_customer": explicit_customer,
		"recipient_email": recipient_email,
		"recipient_name": cstr(
			render_value(cstr(params.get("recipient_name")).strip(), doc, context)
		).strip(),
		"recipient_message": cstr(
			render_value(cstr(params.get("recipient_message")).strip(), doc, context)
		).strip(),
		"expiry_days": expiry_days,
		"note": cstr(render_value(cstr(params.get("note")).strip(), doc, context)).strip(),
	}


def resolve_gift_card_issue_email(
	doc, customer: str | None, explicit_customer: str, context: dict
) -> str | None:
	from commera.notifications import get_portal_user_email

	if not explicit_customer and doc and doc.doctype in STORE_EMAIL_DOCTYPES:
		if email := resolve_store_email_recipient(doc, {}, context):
			return email
	if customer:
		candidate = (
			frappe.db.get_value("Customer", customer, "email_id")
			or get_portal_user_email(customer)
			or get_customer_contact_email(customer)
		)
		return validate_email_address(cstr(candidate).strip()) or None
	return None


def resolve_customer_name(doc) -> str | None:
	if not doc:
		return None
	if doc.doctype == "Customer":
		return doc.name
	if doc.doctype in ("Sales Order", "Commera Gift Card"):
		return doc.get("customer") or None
	if doc.doctype == "Quotation" and doc.get("quotation_to") == "Customer":
		return doc.get("party_name") or None
	return None


def resolve_store_email_recipient(doc, params: dict, context: dict) -> str | None:
	from commera.notifications import get_order_recipient, get_portal_user_email

	override = cstr(render_value(cstr(params.get("recipient_email")).strip(), doc, context)).strip()
	if override:
		return validate_email_address(override) or None

	candidate = None
	if doc.doctype == "Sales Order":
		candidate = get_order_recipient(doc)
	elif doc.doctype == ABANDONED_CHECKOUT_DOCTYPE:
		candidate = doc.get("email")
	elif doc.doctype == "OOS Notify Subscription":
		user = cstr(doc.get("user")).strip()
		if user and user not in ("Administrator", "Guest"):
			candidate = frappe.db.get_value("User", user, "email") or user
	elif doc.doctype == "Quotation":
		candidate = doc.get("contact_email") or (
			get_portal_user_email(doc.party_name) if doc.get("quotation_to") == "Customer" else None
		)
	elif doc.doctype == "Customer":
		candidate = (
			doc.get("email_id") or get_portal_user_email(doc.name) or get_customer_contact_email(doc.name)
		)
	elif doc.doctype == "Product Review":
		if doc.get("sales_order") and frappe.db.exists("Sales Order", doc.sales_order):
			candidate = get_order_recipient(frappe.get_doc("Sales Order", doc.sales_order))
		if not candidate and doc.get("owner") and doc.owner not in ("Administrator", "Guest"):
			candidate = doc.owner
	elif doc.doctype == "Commera Gift Card":
		from commera.gift_cards.emails import get_customer_email_for_card

		candidate = get_customer_email_for_card(doc) or doc.get("recipient_email")

	return validate_email_address(cstr(candidate).strip()) or None


def get_customer_contact_email(customer_name: str) -> str | None:
	contact_name = frappe.db.get_value("Customer", customer_name, "customer_primary_contact")
	if not contact_name:
		return None
	return frappe.db.get_value("Contact", contact_name, "email_id")


def resolve_store_email_language(doc) -> str | None:
	if doc.get("language"):
		return doc.language
	if doc.doctype in ("Product Review", "Commera Gift Card") and doc.get("sales_order"):
		return frappe.db.get_value("Sales Order", doc.sales_order, "language")
	return None


def validate_button_url(raw_url: str) -> str:
	url = cstr(raw_url).strip()
	if not url:
		return ""
	error = AutomationParamError(
		_("Button URL must start with /, http://, or https://."),
		fieldname="button_url",
	)
	if "\\" in url or any(ord(ch) < 32 for ch in url):
		raise error
	if url.startswith("/"):
		if url.startswith("//"):
			raise error
		first_segment = url[1:].split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
		if ":" in first_segment:
			raise error
		candidate = f"{get_order_email_origin().rstrip('/')}{url}"
	else:
		candidate = url
	try:
		parsed = urlsplit(candidate)
	except ValueError as exc:
		raise error from exc
	if parsed.scheme in ("http", "https") and parsed.netloc:
		return candidate
	raise error


HTML_TAG_RE = re.compile(r"<\s*/?\s*[a-z][a-z0-9]*\b[^>]*>", re.IGNORECASE)


def format_store_email_message(raw_message: str, *, allow_html: bool = True) -> str:
	text = cstr(raw_message).strip()
	if not text:
		return ""
	if allow_html and HTML_TAG_RE.search(text):
		return sanitize_html(text, always_sanitize=True)
	paragraphs = [part.strip() for part in re.split(r"\r?\n\s*\r?\n", text) if part.strip()]
	rendered = "".join(
		f"<p>{html.escape(part).replace(chr(13), '').replace(chr(10), '<br>')}</p>" for part in paragraphs
	)
	return sanitize_html(rendered, always_sanitize=True)


class UnsubscribeAnchorFinder(HTMLParser):
	def __init__(self, target_url: str):
		super().__init__()
		self.target_url = target_url
		self.found = False

	def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
		if tag.lower() != "a" or self.found:
			return
		for name, value in attrs:
			if name.lower() == "href" and value == self.target_url:
				self.found = True
				return


def has_unsubscribe_anchor(markup: str, target_url: str) -> bool:
	finder = UnsubscribeAnchorFinder(target_url)
	finder.feed(markup)
	return finder.found


def render_store_email_template(
	doc, params: dict, context: dict, brand: dict, *, unsubscribe_url: str = ""
) -> tuple[str, dict]:
	template_name = cstr(params.get("email_template")).strip()
	template = frappe.get_doc("Email Template", template_name)
	frappe.has_permission("Email Template", ptype="read", doc=template, throw=True)
	values = {
		**render_context(doc, context),
		"brand": brand,
		"store_name": brand["name"],
		"unsubscribe_url": unsubscribe_url,
	}
	rule = (context or {}).get("rule")
	# Use Frappe's trust-aware renderer so untrusted flows cannot reach frappe.db globals.
	subject = render_flow_template(cstr(template.subject), values, rule)
	raw_body = render_flow_template(cstr(template.response_ or ""), values, rule)
	message = sanitize_html(raw_body, always_sanitize=True)
	if unsubscribe_url and not has_unsubscribe_anchor(message, unsubscribe_url):
		escaped_url = html.escape(unsubscribe_url, quote=True)
		escaped_label = html.escape(_("Unsubscribe"))
		message = (
			f'{message}<p style="margin-top:24px;font-size:12px;color:#7c7c7c">'
			f'<a href="{escaped_url}" style="color:#383838;text-decoration:underline">{escaped_label}</a></p>'
		)
	return subject, {"message": message}


def render_store_email(
	doc, params: dict, context: dict, brand: dict, *, unsubscribe_url: str = ""
) -> tuple[str, dict]:
	subject = cstr(render_value(cstr(params.get("subject")).strip(), doc, context)).strip()
	heading = cstr(render_value(cstr(params.get("heading")).strip(), doc, context)).strip()
	template_message = cstr(params.get("message") or "")
	raw_message = cstr(render_value(template_message, doc, context))
	# Escape rendered values when the merchant wrote plain text so shopper input cannot inject tags.
	message_html = format_store_email_message(
		raw_message, allow_html=bool(HTML_TAG_RE.search(template_message))
	)
	button_label = cstr(render_value(cstr(params.get("button_label")).strip(), doc, context)).strip()
	raw_url = cstr(render_value(cstr(params.get("button_url")).strip(), doc, context)).strip()
	button_url = validate_button_url(raw_url) if raw_url else ""

	return subject, {
		"template": "commera_automation_email",
		"args": {
			"brand": brand,
			"language": frappe.local.lang,
			"subject": subject,
			"preheader": heading or subject,
			"heading": heading,
			"message_html": message_html,
			"button_label": button_label,
			"button_url": button_url,
			"unsubscribe_url": unsubscribe_url,
		},
	}


def render_quote_reminder(
	doc, params: dict, context: dict, brand: dict, *, unsubscribe_url: str = ""
) -> tuple[str, dict]:
	from commera.notifications import get_quote_path

	params = {
		**params,
		"button_label": cstr(params.get("button_label")).strip() or _("Review quote"),
		"button_url": get_quote_path(doc),
	}
	return render_store_email(doc, params, context, brand, unsubscribe_url=unsubscribe_url)
