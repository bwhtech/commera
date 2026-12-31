# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Read and write helpers for Commera Gift Card Settings."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils.data import cint, cstr, flt

from commera.emails.notifications import is_customer_email_enabled
from commera.gift_cards.accounting import SETTINGS_DOCTYPE
from commera.gift_cards.emails import EMAIL_ISSUED, EMAIL_RECEIVED
from commera.platform.store_config import get_store_company, get_store_currency

SETTINGS_FIELDS = (
	"enabled",
	"liability_account",
	"promotional_expense_account",
	"breakage_income_account",
	"tax_exempt_item_tax_template",
	"default_expiry_policy",
	"default_expiry_value",
	"default_expiry_unit",
	"max_issue_amount",
	"max_cards_per_order",
	"allow_gift_card_purchase_with_gift_card",
	"allow_targeted_discounts_on_gift_cards",
	"post_gl_on_manual_issue",
	"enable_public_balance_checker",
)
CHECK_FIELDS = frozenset(
	{
		"enabled",
		"allow_gift_card_purchase_with_gift_card",
		"allow_targeted_discounts_on_gift_cards",
		"post_gl_on_manual_issue",
		"enable_public_balance_checker",
	}
)
INT_FIELDS = frozenset({"default_expiry_value", "max_cards_per_order"})
CURRENCY_FIELDS = frozenset({"max_issue_amount"})


def is_gift_cards_enabled() -> bool:
	return bool(cint(frappe.db.get_single_value(SETTINGS_DOCTYPE, "enabled")))


def get_gift_card_context() -> dict:
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	enabled = bool(cint(settings.enabled))
	return {
		"enabled": enabled,
		"balance_checker_enabled": bool(enabled and cint(settings.enable_public_balance_checker)),
		"recipient_email_enabled": bool(is_customer_email_enabled(EMAIL_RECEIVED)),
	}


def get_gift_card_settings_payload() -> dict:
	settings = frappe.get_doc(SETTINGS_DOCTYPE)
	company = get_store_company()
	payload = {field: format_setting_value(field, settings.get(field)) for field in SETTINGS_FIELDS}
	payload["company"] = company or ""
	payload["currency"] = get_store_currency(company) if company else ""
	payload["recipient_email_enabled"] = bool(is_customer_email_enabled(EMAIL_RECEIVED))
	payload["issued_email_enabled"] = bool(is_customer_email_enabled(EMAIL_ISSUED))
	payload["options"] = get_settings_options(company) if company else empty_options()
	return payload


def save_gift_card_settings_values(values: dict) -> dict:
	settings = frappe.get_doc(SETTINGS_DOCTYPE)
	for field in SETTINGS_FIELDS:
		if field not in values:
			continue
		settings.set(field, coerce_setting_value(field, values[field]))
	if values.get("default_expiry_policy") == "After Duration":
		if "default_expiry_value" not in values and cint(settings.default_expiry_value) <= 0:
			settings.default_expiry_value = 1
		if "default_expiry_unit" not in values and settings.default_expiry_unit not in (
			"Days",
			"Months",
			"Years",
		):
			settings.default_expiry_unit = "Years"
	settings.save()
	return get_gift_card_settings_payload()


def coerce_setting_value(field: str, value):
	if field in CHECK_FIELDS or field in INT_FIELDS:
		return cint(value)
	if field in CURRENCY_FIELDS:
		return flt(value)
	return cstr(value).strip() or None


def format_setting_value(field: str, value):
	if field in CHECK_FIELDS or field in INT_FIELDS:
		return cint(value)
	if field in CURRENCY_FIELDS:
		return flt(value)
	return value or ""


def empty_options() -> dict:
	return {
		"liability_accounts": [],
		"expense_accounts": [],
		"income_accounts": [],
		"offset_accounts": [],
		"item_tax_templates": [],
	}


def get_settings_options(company: str) -> dict:
	return {
		"liability_accounts": get_account_options(company, "Liability", empty_account_type_only=True),
		"expense_accounts": get_account_options(company, "Expense"),
		"income_accounts": get_account_options(company, "Income"),
		"offset_accounts": get_migration_offset_options(company),
		"item_tax_templates": [
			{"label": row.title or row.name, "value": row.name}
			for row in frappe.get_all(
				"Item Tax Template",
				filters={"company": company, "disabled": 0},
				fields=["name", "title"],
				order_by="title asc",
				limit=200,
			)
		],
	}


def get_migration_offset_options(company: str) -> list[dict]:
	rows = frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 0, "disabled": 0},
		or_filters={
			"account_type": "Temporary",
			"root_type": ("in", ["Expense", "Equity"]),
		},
		fields=["name", "account_name", "account_type"],
		order_by="name asc",
		limit=200,
	)
	rows.sort(key=lambda row: (0 if row.account_type == "Temporary" else 1, row.name))
	return [{"label": row.account_name or row.name, "value": row.name} for row in rows]


def get_account_options(company: str, root_type: str, *, empty_account_type_only: bool = False) -> list[dict]:
	filters = {"company": company, "is_group": 0, "disabled": 0, "root_type": root_type}
	if empty_account_type_only:
		filters["account_type"] = ("in", ["", None])
	rows = frappe.get_all(
		"Account",
		filters=filters,
		fields=["name", "account_name"],
		order_by="name asc",
		limit=200,
	)
	return [{"label": row.account_name or row.name, "value": row.name} for row in rows]


def validate_configured_account(
	account: str | None, company: str, root_type: str, *, require_empty_type: bool = False
):
	if not account:
		return
	details = frappe.db.get_value(
		"Account",
		account,
		["company", "root_type", "account_type", "is_group", "disabled"],
		as_dict=True,
	)
	if not details or details.company != company or cint(details.is_group) or cint(details.disabled):
		frappe.throw(_("Account {0} must be an active ledger account for {1}.").format(account, company))
	if details.root_type != root_type:
		frappe.throw(_("Account {0} must be a {1} account.").format(account, root_type))
	if require_empty_type and cstr(details.account_type).strip():
		frappe.throw(_("Gift card liability account {0} must have an empty account type.").format(account))
