# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Merchant Admin API for Gift Cards settings and lifecycle management."""

from __future__ import annotations

import frappe
from frappe import _

from commera.gift_cards import breakage, bulk, emails, ledger, products
from commera.gift_cards.queries import (
	GIFT_CARD_DOCTYPE,
	PAGE_LENGTH,
	get_gift_card_detail,
	list_gift_cards,
)
from commera.gift_cards.settings import (
	SETTINGS_DOCTYPE,
	get_gift_card_settings_payload,
	save_gift_card_settings_values,
)
from commera.platform.db import retry_on_deadlock
from commera.platform.roles import is_commera_admin


def require_gift_card_admin(doctype: str, ptype: str = "read") -> None:
	if not is_commera_admin():
		frappe.throw(_("You do not have permission to access gift cards."), frappe.PermissionError)
	frappe.has_permission(doctype, ptype=ptype, throw=True)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_gift_card_settings() -> dict:
	require_gift_card_admin(SETTINGS_DOCTYPE, "read")
	return get_gift_card_settings_payload()


@frappe.whitelist(methods=["POST"])
def save_gift_card_settings(
	enabled: int | bool | None = None,
	liability_account: str | None = None,
	promotional_expense_account: str | None = None,
	breakage_income_account: str | None = None,
	tax_exempt_item_tax_template: str | None = None,
	default_expiry_policy: str | None = None,
	default_expiry_value: int | None = None,
	default_expiry_unit: str | None = None,
	max_issue_amount: float | None = None,
	max_cards_per_order: int | None = None,
	allow_gift_card_purchase_with_gift_card: int | bool | None = None,
	allow_targeted_discounts_on_gift_cards: int | bool | None = None,
	post_gl_on_manual_issue: int | bool | None = None,
	enable_public_balance_checker: int | bool | None = None,
) -> dict:
	require_gift_card_admin(SETTINGS_DOCTYPE, "write")
	values = {
		key: value
		for key, value in {
			"enabled": enabled,
			"liability_account": liability_account,
			"promotional_expense_account": promotional_expense_account,
			"breakage_income_account": breakage_income_account,
			"tax_exempt_item_tax_template": tax_exempt_item_tax_template,
			"default_expiry_policy": default_expiry_policy,
			"default_expiry_value": default_expiry_value,
			"default_expiry_unit": default_expiry_unit,
			"max_issue_amount": max_issue_amount,
			"max_cards_per_order": max_cards_per_order,
			"allow_gift_card_purchase_with_gift_card": allow_gift_card_purchase_with_gift_card,
			"allow_targeted_discounts_on_gift_cards": allow_targeted_discounts_on_gift_cards,
			"post_gl_on_manual_issue": post_gl_on_manual_issue,
			"enable_public_balance_checker": enable_public_balance_checker,
		}.items()
		if value is not None
	}
	return save_gift_card_settings_values(values)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_gift_cards(
	tab: str = "all",
	search: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	sort_by: str = "created",
	sort_order: str = "desc",
	customer: str | None = None,
	source: str | None = None,
	currency: str | None = None,
) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "read")
	return list_gift_cards(
		tab=tab,
		search=search,
		start=start,
		page_length=page_length,
		sort_by=sort_by,
		sort_order=sort_order,
		customer=customer,
		source=source,
		currency=currency,
	)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_gift_card(name: str) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "read")
	return get_gift_card_detail(name)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def issue_gift_card(
	initial_value: float,
	currency: str | None = None,
	code: str | None = None,
	customer: str | None = None,
	purchaser_email: str | None = None,
	expires_on: str | None = None,
	note: str | None = None,
	send_to_recipient: int | bool = 0,
	recipient_name: str | None = None,
	recipient_email: str | None = None,
	recipient_message: str | None = None,
	send_on: str | None = None,
	recipient_timezone_offset: int | None = None,
	template_suffix: str | None = None,
	post_gl: int | bool | None = None,
	send_email: int | bool = 0,
	idempotency_key: str | None = None,
) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "create")
	return ledger.issue(
		initial_value=initial_value,
		currency=currency,
		code=code,
		customer=customer,
		purchaser_email=purchaser_email,
		expires_on=expires_on,
		note=note,
		send_to_recipient=send_to_recipient,
		recipient_name=recipient_name,
		recipient_email=recipient_email,
		recipient_message=recipient_message,
		send_on=send_on,
		recipient_timezone_offset=recipient_timezone_offset,
		template_suffix=template_suffix,
		post_gl=post_gl,
		send_email=send_email,
		idempotency_key=idempotency_key,
	)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def update_gift_card(
	name: str,
	expires_on: str | None = None,
	customer: str | None = None,
	note: str | None = None,
	send_to_recipient: int | bool | None = None,
	recipient_name: str | None = None,
	recipient_email: str | None = None,
	recipient_message: str | None = None,
	send_on: str | None = None,
	recipient_timezone_offset: int | None = None,
	scheduled_send_at: str | None = None,
	template_suffix: str | None = None,
) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "write")
	values = {
		key: value
		for key, value in {
			"expires_on": expires_on,
			"customer": customer,
			"note": note,
			"send_to_recipient": send_to_recipient,
			"recipient_name": recipient_name,
			"recipient_email": recipient_email,
			"recipient_message": recipient_message,
			"send_on": send_on,
			"recipient_timezone_offset": recipient_timezone_offset,
			"scheduled_send_at": scheduled_send_at,
			"template_suffix": template_suffix,
		}.items()
		if value is not None
	}
	return ledger.update(name, values)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def credit_gift_card(
	name: str,
	amount: float,
	note: str | None = None,
	idempotency_key: str | None = None,
	post_gl: int | bool | None = None,
) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "write")
	return ledger.credit(
		name,
		amount,
		note=note,
		idempotency_key=idempotency_key,
		post_gl=post_gl,
	)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def debit_gift_card(
	name: str,
	amount: float,
	note: str | None = None,
	idempotency_key: str | None = None,
	post_gl: int | bool | None = None,
) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "write")
	return ledger.debit(
		name,
		amount,
		note=note,
		idempotency_key=idempotency_key,
		post_gl=post_gl,
	)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def freeze_gift_card(name: str, reason: str | None = None) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "write")
	return ledger.freeze(name, reason=reason)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def unfreeze_gift_card(name: str) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "write")
	return ledger.unfreeze(name)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def disable_gift_card(
	name: str,
	reason: str | None = None,
	recognize_breakage: int | bool = 0,
) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "write")
	return ledger.disable(name, reason=reason, recognize_breakage=recognize_breakage)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_gift_card_product_defaults() -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "create")
	return products.get_gift_card_product_defaults()


@frappe.whitelist(methods=["POST"])
def create_gift_card_product(
	title: str,
	denominations: list | str,
	category: str | None = None,
	collections: list | str | None = None,
	description: str | None = None,
	expiry_days: int | None = None,
	template_suffix: str | None = None,
	publish: int | bool = 0,
	gst_hsn_code: str | None = None,
) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "create")
	return products.create_gift_card_product(
		title=title,
		denominations=denominations,
		category=category,
		collections=collections,
		description=description,
		expiry_days=expiry_days,
		template_suffix=template_suffix,
		publish=publish,
		gst_hsn_code=gst_hsn_code,
	)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def resend_notification(name: str, target: str = "recipient") -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "write")
	return emails.resend_gift_card_notification(name, target=target)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def bulk_issue_gift_cards(
	mode: str = "generate",
	count: int | None = None,
	initial_value: float | None = None,
	currency: str | None = None,
	code_prefix: str | None = None,
	expires_on: str | None = None,
	note: str | None = None,
	post_gl: int | bool | None = None,
	offset_account: str | None = None,
	csv_content: str | None = None,
	run_in_background: int | bool | None = None,
	request_key: str | None = None,
) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "create")
	return bulk.bulk_issue_gift_cards(
		mode=mode,
		count=count,
		initial_value=initial_value,
		currency=currency,
		code_prefix=code_prefix,
		expires_on=expires_on,
		note=note,
		post_gl=post_gl,
		offset_account=offset_account,
		csv_content=csv_content,
		run_in_background=run_in_background,
		request_key=request_key,
	)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_bulk_gift_card_job(job_token: str) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "read")
	return bulk.get_bulk_gift_card_job(job_token)


@frappe.whitelist(methods=["POST"])
def download_bulk_gift_card_csv(download_token: str) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "create")
	return bulk.download_bulk_gift_card_csv(download_token)


@frappe.whitelist(methods=["POST"])
def confirm_bulk_gift_card_csv_download(download_token: str) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "write")
	return bulk.confirm_bulk_gift_card_csv_download(download_token)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def preview_breakage(
	as_of_date: str | None = None,
	gift_cards: list[str] | str | None = None,
) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "read")
	return breakage.preview_breakage(as_of_date=as_of_date, gift_cards=gift_cards)


@frappe.whitelist(methods=["POST"])
@retry_on_deadlock
def recognize_breakage(
	gift_cards: list[str] | str | None = None,
	as_of_date: str | None = None,
	note: str | None = None,
) -> dict:
	require_gift_card_admin(GIFT_CARD_DOCTYPE, "write")
	return breakage.recognize_breakage(gift_cards=gift_cards, as_of_date=as_of_date, note=note)
