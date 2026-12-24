# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""CSV migration import for bringing external gift card balances into Commera."""

from __future__ import annotations

import csv
import datetime
import io
import math
import re
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import validate_email_address
from frappe.utils.data import cint, cstr, flt, getdate, today

from commera.gift_cards.accounting import (
	SETTINGS_DOCTYPE,
	ensure_gift_card_accounting,
	resolve_company_accounts,
	validate_active_offset_account,
)
from commera.gift_cards.codes import (
	CUSTOM_CODE_PATTERN,
	MAX_CUSTOM_CODE_LENGTH,
	MIN_CUSTOM_CODE_LENGTH,
	format_gift_card_code,
	generate_public_token,
	get_last_characters,
	hash_gift_card_code,
	normalize_gift_card_code,
)
from commera.gift_cards.gl import convert_amount_for_reporting, post_batch_issue_journal_entry
from commera.gift_cards.ledger import STATUS_ACTIVE, append_transaction
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE
from commera.store_config import get_store_company, get_store_currency

MAX_IMPORT_ROWS = 1000
HEADER_CLEAN_PATTERN = re.compile(r"[^a-z0-9]+")

COLUMN_ALIASES = {
	"code": "code",
	"gift_card_code": "code",
	"card_code": "code",
	"balance": "balance",
	"remaining_balance": "balance",
	"current_balance": "balance",
	"amount": "balance",
	"initial_value": "initial_value",
	"original_value": "initial_value",
	"initial_amount": "initial_value",
	"face_value": "initial_value",
	"currency": "currency",
	"currency_code": "currency",
	"customer": "customer",
	"customer_id": "customer",
	"customer_name": "customer",
	"customer_email": "customer",
	"recipient_email": "recipient_email",
	"recipient_name": "recipient_name",
	"expires_on": "expires_on",
	"expiry_date": "expires_on",
	"expiration_date": "expires_on",
	"expires": "expires_on",
	"note": "note",
	"notes": "note",
	"memo": "note",
}


def resolve_migration_offset_account(company: str, offset_account: str | None = None) -> str:
	if cstr(offset_account).strip():
		return validate_active_offset_account(offset_account, company)
	temporary = frappe.db.get_value(
		"Account",
		{"company": company, "is_group": 0, "disabled": 0, "account_type": "Temporary"},
		"name",
		order_by="name asc",
	)
	if temporary:
		return temporary
	named_opening = frappe.db.get_value(
		"Account",
		{"company": company, "is_group": 0, "disabled": 0, "account_name": "Temporary Opening"},
		"name",
	)
	if named_opening:
		return named_opening
	return resolve_company_accounts(company)["promotional_expense_account"]


def parse_migration_csv(csv_content: str | None) -> list[tuple[int, dict[str, str]]]:
	text = cstr(csv_content).lstrip("\ufeff")
	if not text.strip():
		frappe.throw(_("CSV content is empty."))

	reader = csv.reader(io.StringIO(text))
	raw_headers = next(reader, None)
	if not raw_headers:
		frappe.throw(_("CSV content is empty."))

	column_map = map_csv_headers(raw_headers)
	if "code" not in column_map or "balance" not in column_map:
		frappe.throw(_("CSV must include 'code' and 'balance' columns."))

	rows: list[tuple[int, dict[str, str]]] = []
	for row_number, raw_row in enumerate(reader, start=2):
		if not any(cstr(cell).strip() for cell in raw_row):
			continue
		record = {}
		for canonical, index in column_map.items():
			record[canonical] = cstr(raw_row[index]).strip() if index < len(raw_row) else ""
		rows.append((row_number, record))

	if not rows:
		frappe.throw(_("CSV contains no gift card rows to import."))
	if len(rows) > MAX_IMPORT_ROWS:
		frappe.throw(_("CSV import cannot exceed {0} rows per upload.").format(MAX_IMPORT_ROWS))
	return rows


def execute_csv_migration_import(
	job_token: str,
	*,
	csv_content: str | None,
	post_gl: int | bool | None = None,
	offset_account: str | None = None,
) -> dict:
	from commera.gift_cards.bulk import fetch_masked_cards, save_job_state

	company = get_store_company()
	if not company:
		frappe.throw(_("Set a company in store settings before importing gift cards."))

	default_currency = get_store_currency(company)
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	should_post_gl = (
		bool(cint(post_gl)) if post_gl is not None else bool(cint(settings.post_gl_on_manual_issue))
	)
	resolved_offset = (
		resolve_migration_offset_account(company, offset_account)
		if should_post_gl or cstr(offset_account).strip()
		else None
	)

	parsed_rows = parse_migration_csv(csv_content)
	valid_rows, errors = validate_import_rows(parsed_rows, default_currency)

	created_names: list[str] = []
	created_balances: list[tuple[str, float, str, str | None]] = []
	for item in valid_rows:
		card = frappe.get_doc(
			{
				"doctype": GIFT_CARD_DOCTYPE,
				"code_hash": item["code_hash"],
				"code_secret": item["formatted_code"],
				"last_characters": item["last_characters"],
				"public_token": generate_public_token(),
				"status": STATUS_ACTIVE,
				"source": "Bulk Import",
				"company": company,
				"currency": item["currency"],
				"initial_value": item["initial_value"],
				"balance": item["balance"],
				"reserved_amount": 0.0,
				"expires_on": item["expires_on"],
				"customer": item["customer"],
				"send_to_recipient": 1 if item["recipient_email"] else 0,
				"recipient_email": item["recipient_email"],
				"recipient_name": item["recipient_name"],
				"note": item["note"],
			}
		)
		card.insert()
		created_names.append(card.name)
		created_balances.append((card.name, item["balance"], item["currency"], item["note"]))

	balances_by_currency: dict[str, list[tuple[str, float, str | None]]] = defaultdict(list)
	for card_name, balance, currency, row_note in created_balances:
		balances_by_currency[currency].append((card_name, balance, row_note))

	journal_entries_by_currency: dict[str, str] = {}
	journal_entries: list[str] = []
	if should_post_gl and created_names:
		ensure_gift_card_accounting(company)
		for card_currency in sorted(balances_by_currency):
			group = balances_by_currency[card_currency]
			group_total = flt(sum(balance for _name, balance, _note in group), 2)
			if group_total <= 0:
				continue
			journal_entry = post_batch_issue_journal_entry(
				company,
				group_total,
				len(group),
				currency=card_currency,
				offset_account=resolved_offset,
				prefix="Gift card CSV migration import",
			)
			journal_entries_by_currency[card_currency] = journal_entry
			journal_entries.append(journal_entry)
			frappe.db.set_value(
				GIFT_CARD_DOCTYPE,
				{"name": ("in", [card_name for card_name, _balance, _note in group])},
				"issue_journal_entry",
				journal_entry,
				update_modified=False,
			)

	default_note = _("Migrated via CSV import")
	for card_name, balance, currency, row_note in created_balances:
		append_transaction(
			card_name,
			currency,
			transaction_type="Issue",
			amount=balance,
			balance_after=balance,
			journal_entry=journal_entries_by_currency.get(currency),
			note=row_note or default_note,
		)

	totals_by_currency = [
		{
			"currency": card_currency,
			"amount": flt(sum(balance for _name, balance, _note in balances_by_currency[card_currency]), 2),
		}
		for card_currency in sorted(balances_by_currency)
	]
	if len(totals_by_currency) == 1:
		summary_currency = totals_by_currency[0]["currency"]
		total_amount = totals_by_currency[0]["amount"]
	else:
		summary_currency = default_currency
		total_amount = flt(
			sum(
				convert_amount_for_reporting(row["amount"], row["currency"], default_currency)
				for row in totals_by_currency
			),
			2,
		)

	state = {
		"job_token": job_token,
		"mode": "import",
		"status": "completed",
		"total": len(parsed_rows),
		"processed": len(parsed_rows),
		"created_count": len(created_names),
		"skipped_count": len(errors),
		"total_amount": total_amount,
		"currency": summary_currency,
		"totals_by_currency": totals_by_currency,
		"journal_entry": journal_entries[0] if journal_entries else None,
		"journal_entries": journal_entries,
		"download_token": None,
		"errors": errors,
		"gift_cards": fetch_masked_cards(created_names),
	}
	save_job_state(job_token, state)
	return state


def validate_import_rows(
	parsed_rows: list[tuple[int, dict[str, str]]],
	default_currency: str,
) -> tuple[list[dict], list[dict]]:
	candidate_hashes = []
	candidate_currencies = {default_currency}
	candidate_customers = set()

	for _row_number, record in parsed_rows:
		normalized = normalize_gift_card_code(record.get("code"))
		if normalized:
			candidate_hashes.append(hash_gift_card_code(normalized))
		if currency := cstr(record.get("currency")).strip().upper():
			candidate_currencies.add(currency)
		if customer := cstr(record.get("customer")).strip():
			candidate_customers.add(customer)

	existing_hashes = fetch_existing_hashes(candidate_hashes)
	valid_currencies = fetch_valid_currencies(candidate_currencies)
	customer_lookup = fetch_customer_lookup(candidate_customers)
	today_date = getdate(today())

	seen_hashes: set[str] = set()
	valid_rows: list[dict] = []
	errors: list[dict] = []

	for row_number, record in parsed_rows:
		validated, error_message = validate_single_import_row(
			record,
			default_currency=default_currency,
			today_date=today_date,
			existing_hashes=existing_hashes,
			seen_hashes=seen_hashes,
			valid_currencies=valid_currencies,
			customer_lookup=customer_lookup,
		)
		if error_message:
			errors.append({"row": row_number, "message": error_message})
			continue
		seen_hashes.add(validated["code_hash"])
		valid_rows.append(validated)

	return valid_rows, errors


def validate_single_import_row(
	record: dict[str, str],
	*,
	default_currency: str,
	today_date,
	existing_hashes: set[str],
	seen_hashes: set[str],
	valid_currencies: set[str],
	customer_lookup: dict[str, str],
) -> tuple[dict | None, str | None]:
	normalized_code = normalize_gift_card_code(record.get("code"))
	if not normalized_code:
		return None, _("Gift card code is required.")
	if len(normalized_code) < MIN_CUSTOM_CODE_LENGTH or len(normalized_code) > MAX_CUSTOM_CODE_LENGTH:
		return None, _("Gift card code must be between {0} and {1} alphanumeric characters.").format(
			MIN_CUSTOM_CODE_LENGTH, MAX_CUSTOM_CODE_LENGTH
		)
	if not CUSTOM_CODE_PATTERN.match(normalized_code):
		return None, _("Gift card code may contain only letters and numbers.")

	code_hash = hash_gift_card_code(normalized_code)
	if code_hash in seen_hashes:
		return None, _("Duplicate gift card code in CSV.")
	if code_hash in existing_hashes:
		return None, _("A gift card with this code already exists.")

	balance = parse_positive_amount(record.get("balance"))
	if balance is None:
		return None, _("Balance must be greater than zero.")

	raw_initial = cstr(record.get("initial_value")).strip()
	if raw_initial:
		initial_value = parse_positive_amount(raw_initial)
		if initial_value is None:
			return None, _("Initial value must be greater than zero.")
		if balance > initial_value:
			return None, _("Remaining balance cannot exceed initial value.")
	else:
		initial_value = balance

	currency = cstr(record.get("currency")).strip().upper() or default_currency
	if currency not in valid_currencies:
		return None, _("Currency {0} does not exist.").format(currency)

	expires_on, date_error = parse_import_expiry(record.get("expires_on"), today_date)
	if date_error:
		return None, date_error

	raw_customer = cstr(record.get("customer")).strip()
	resolved_customer = None
	if raw_customer:
		resolved_customer = customer_lookup.get(raw_customer) or customer_lookup.get(raw_customer.lower())
		if not resolved_customer:
			return None, _("Customer {0} not found.").format(raw_customer)

	recipient_email = cstr(record.get("recipient_email")).strip() or None
	if recipient_email and not validate_email_address(recipient_email, throw=False):
		return None, _("Invalid recipient email address.")

	return {
		"formatted_code": format_gift_card_code(normalized_code),
		"code_hash": code_hash,
		"last_characters": get_last_characters(normalized_code),
		"balance": balance,
		"initial_value": initial_value,
		"currency": currency,
		"expires_on": expires_on,
		"customer": resolved_customer,
		"recipient_email": recipient_email,
		"recipient_name": cstr(record.get("recipient_name")).strip() or None,
		"note": cstr(record.get("note")).strip() or None,
	}, None


def map_csv_headers(raw_headers: list[str]) -> dict[str, int]:
	mapping: dict[str, int] = {}
	for index, header in enumerate(raw_headers):
		key = HEADER_CLEAN_PATTERN.sub("_", cstr(header).strip().lower()).strip("_")
		canonical = COLUMN_ALIASES.get(key)
		if canonical and canonical not in mapping:
			mapping[canonical] = index
	return mapping


def parse_positive_amount(raw: str | None) -> float | None:
	text = cstr(raw).strip().replace(",", "")
	if not text:
		return None
	try:
		numeric = float(text)
	except ValueError:
		return None
	if not math.isfinite(numeric):
		return None
	rounded = flt(numeric, 2)
	return rounded if rounded > 0 else None


def parse_import_expiry(raw: str | None, today_date) -> tuple[datetime.date | None, str | None]:
	text = cstr(raw).strip()
	if not text:
		return None, None
	try:
		parsed = datetime.date.fromisoformat(text)
	except ValueError:
		return None, _("Invalid expiration date. Use YYYY-MM-DD.")
	if parsed < today_date:
		return None, _("Expiration date cannot be in the past.")
	return parsed, None


def fetch_existing_hashes(hashes: list[str]) -> set[str]:
	if not hashes:
		return set()
	return set(
		frappe.get_all(
			GIFT_CARD_DOCTYPE,
			filters={"code_hash": ("in", list(set(hashes)))},
			pluck="code_hash",
		)
	)


def fetch_valid_currencies(currencies: set[str]) -> set[str]:
	if not currencies:
		return set()
	return set(frappe.get_all("Currency", filters={"name": ("in", list(currencies))}, pluck="name"))


def fetch_customer_lookup(raw_customers: set[str]) -> dict[str, str]:
	if not raw_customers:
		return {}
	values = list(raw_customers)
	by_name = frappe.get_all("Customer", filters={"name": ("in", values)}, pluck="name")
	lookup = {name: name for name in by_name}
	remaining = [value for value in values if value not in lookup]
	if remaining:
		by_email = frappe.get_all(
			"Customer",
			filters={"email_id": ("in", remaining)},
			fields=["name", "email_id"],
		)
		for row in by_email:
			if row.email_id:
				lookup[cstr(row.email_id).strip().lower()] = row.name
	return lookup
