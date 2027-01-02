# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Unified batch gift card issuance: bulk code generation, CSV migration import, and Redis CSV export."""

from __future__ import annotations

import csv
import datetime
import hashlib
import io
import math
import re
import secrets

import frappe
from frappe import _
from frappe.utils import validate_email_address
from frappe.utils.data import cint, cstr, flt, getdate, today

from commera.gift_cards.accounting import (
	SETTINGS_DOCTYPE,
	resolve_company_accounts,
	validate_active_offset_account,
)
from commera.gift_cards.codes import (
	format_gift_card_code,
	get_last_characters,
	hash_gift_card_code,
	normalize_gift_card_code,
	validate_code_prefix,
	validate_custom_code_error,
)
from commera.gift_cards.gl import summarize_reporting_amounts
from commera.gift_cards.ledger import get_currency_precision, issue_batch, resolve_expiry_date
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE, SAFE_CARD_FIELDS, serialize_gift_card
from commera.platform.request_keys import run_once_per_request_key
from commera.platform.store_config import get_store_company, get_store_currency

MAX_BULK_COUNT = 1000
MAX_IMPORT_ROWS = 1000
SYNC_BATCH_THRESHOLD = 50
JOB_STATE_TTL_SECONDS = 3600
CSV_DOWNLOAD_TTL_SECONDS = JOB_STATE_TTL_SECONDS
CSV_CACHE_PREFIX = "gc_bulk_csv:"
JOB_CACHE_PREFIX = "gc_bulk_job:"
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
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


def bulk_issue_gift_cards(
	*,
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
	"""Issue a batch now or in the background. A repeated `request_key` returns the first batch's result."""
	resolved_mode = cstr(mode or "generate").strip().lower()
	params = {
		"count": count,
		"initial_value": initial_value,
		"currency": currency,
		"code_prefix": code_prefix,
		"expires_on": expires_on,
		"note": note,
		"post_gl": post_gl,
		"offset_account": offset_account,
		"run_in_background": run_in_background,
	}

	def issue() -> dict:
		state = _start_bulk_batch(resolved_mode, csv_content=csv_content, **params)
		# The replay result is stored as plain JSON, which has no dates.
		return frappe.parse_json(frappe.as_json(state))

	fingerprint_payload = {
		"mode": resolved_mode,
		"csv_sha256": hashlib.sha256(cstr(csv_content).encode()).hexdigest(),
		**{field: cstr(value) for field, value in params.items()},
	}
	return run_once_per_request_key(
		"gift_cards.bulk_issue", cstr(request_key).strip() or None, fingerprint_payload, issue
	)


def _start_bulk_batch(
	mode: str,
	*,
	count: int | None,
	initial_value: float | None,
	currency: str | None,
	code_prefix: str | None,
	expires_on: str | None,
	note: str | None,
	post_gl: int | bool | None,
	offset_account: str | None,
	csv_content: str | None,
	run_in_background: int | bool | None,
) -> dict:
	if mode == "generate":
		payload = _validate_generate_params(
			count=count,
			initial_value=initial_value,
			currency=currency,
			code_prefix=code_prefix,
			expires_on=expires_on,
			note=note,
			post_gl=post_gl,
			offset_account=offset_account,
		)
		return _dispatch_bulk_job(
			"generate", payload["count"], payload["currency"], payload, run_in_background
		)
	if mode == "import":
		payload = _validate_import_params(
			csv_content=csv_content,
			post_gl=post_gl,
			offset_account=offset_account,
		)
		return _dispatch_bulk_job("import", payload["total"], payload["currency"], payload, run_in_background)
	frappe.throw(_("Unsupported bulk gift card mode: {0}.").format(mode))


def run_bulk_gift_card_job(*, job_token: str, mode: str, payload: dict) -> dict:
	"""Single background worker executing either generate or import batch issuance."""
	total = cint(payload.get("count") if mode == "generate" else payload.get("total"))
	currency = cstr(payload.get("currency"))
	try:
		state = load_job_state(job_token) or _build_queued_job_state(job_token, mode, total, currency)
		state["status"] = "running"
		save_job_state(job_token, state)
		return _execute_bulk_batch(job_token, mode, payload)
	except Exception as exc:
		failed = {
			"job_token": job_token,
			"mode": mode,
			"status": "failed",
			"error": cstr(exc),
			"created_count": 0,
			"skipped_count": 0,
			"total": total,
			"processed": 0,
		}
		save_job_state(job_token, failed)
		raise


def get_bulk_gift_card_job(job_token: str) -> dict:
	token = cstr(job_token).strip()
	if not token:
		frappe.throw(_("Bulk job token is required."))
	state = load_job_state(token)
	if not state:
		frappe.throw(_("Bulk gift card job was not found or has expired."), frappe.DoesNotExistError)
	return state


def download_bulk_gift_card_csv(download_token: str) -> dict:
	token = cstr(download_token).strip()
	if not token:
		frappe.throw(_("Download token is required."))
	payload = _load_bulk_csv(token)
	if not payload:
		frappe.throw(_("This CSV download link has expired or was already cleared."))
	_validate_bulk_csv_owner(payload)
	return {
		"filename": payload["filename"],
		"csv": payload["csv"],
		"created_count": payload["created_count"],
	}


def confirm_bulk_gift_card_csv_download(download_token: str) -> dict:
	"""Clear the plaintext codes once the merchant has saved them; a repeated call changes nothing."""
	token = cstr(download_token).strip()
	if not token:
		frappe.throw(_("Download token is required."))
	if payload := _load_bulk_csv(token):
		_validate_bulk_csv_owner(payload)
		frappe.cache.delete_value(f"{CSV_CACHE_PREFIX}{token}")
	return {"cleared": True}


def _load_bulk_csv(token: str) -> dict | None:
	return frappe.cache.get_value(f"{CSV_CACHE_PREFIX}{token}", expires=True, use_local_cache=False)


def _validate_bulk_csv_owner(payload: dict) -> None:
	if frappe.session.user not in (payload.get("created_by"), "Administrator"):
		frappe.throw(_("You do not have permission to download this CSV."), frappe.PermissionError)


def parse_migration_csv(csv_content: str | None) -> list[tuple[int, dict[str, str]]]:
	text = cstr(csv_content).lstrip("\ufeff")
	if not text.strip():
		frappe.throw(_("CSV content is empty."))

	reader = csv.reader(io.StringIO(text))
	raw_headers = next(reader, None)
	if not raw_headers:
		frappe.throw(_("CSV content is empty."))

	column_map = _map_csv_headers(raw_headers)
	if "code" not in column_map or "balance" not in column_map:
		frappe.throw(_("CSV must include 'code' and 'balance' columns."))

	rows: list[tuple[int, dict[str, str]]] = []
	for row_number, raw_row in enumerate(reader, start=2):
		if not any(cstr(cell).strip() for cell in raw_row):
			continue
		record = {
			canonical: cstr(raw_row[index]).strip() if index < len(raw_row) else ""
			for canonical, index in column_map.items()
		}
		rows.append((row_number, record))

	if not rows:
		frappe.throw(_("CSV contains no gift card rows to import."))
	if len(rows) > MAX_IMPORT_ROWS:
		frappe.throw(_("CSV import cannot exceed {0} rows per upload.").format(MAX_IMPORT_ROWS))
	return rows


def _dispatch_bulk_job(
	mode: str, total: int, currency: str, payload: dict, run_in_background: int | bool | None
) -> dict:
	job_token = secrets.token_urlsafe(24)
	should_queue = (
		bool(cint(run_in_background)) if run_in_background is not None else total > SYNC_BATCH_THRESHOLD
	)
	if should_queue:
		state = _build_queued_job_state(job_token, mode, total, currency)
		save_job_state(job_token, state)
		frappe.enqueue(
			"commera.gift_cards.bulk.run_bulk_gift_card_job",
			queue="long",
			enqueue_after_commit=True,
			job_token=job_token,
			mode=mode,
			payload=payload,
		)
		return state
	return _execute_bulk_batch(job_token, mode, payload)


def _execute_bulk_batch(job_token: str, mode: str, payload: dict) -> dict:
	if mode == "generate":
		count = cint(payload["count"])
		precision = get_currency_precision(payload["currency"])
		face_value = flt(payload["initial_value"], precision)
		items = [
			{
				"initial_value": face_value,
				"balance": face_value,
				"currency": payload["currency"],
				"expires_on": payload["expires_on"],
				"note": payload["note"],
			}
			for _index in range(count)
		]
		batch = issue_batch(
			items,
			company=payload["company"],
			source="Manual",
			code_prefix=payload["code_prefix"],
			post_gl=payload["post_gl"],
			offset_account=payload["offset_account"],
			gl_remark_prefix="Bulk gift card generation",
			gl_note=payload["note"],
		)
		csv_rows = [
			[
				card["name"],
				card["code"],
				f"{card['balance']:.{precision}f}",
				card["currency"],
				cstr(card["expires_on"] or ""),
				_sanitize_csv_cell(card["note"] or ""),
			]
			for card in batch["cards"]
		]
		download_token = _store_bulk_csv(
			csv_text=_render_generated_csv(csv_rows),
			filename=f"gift-cards-{today()}-{count}.csv",
			created_count=count,
			created_by=payload["created_by"],
		)
		errors: list[dict] = []
		total_rows = count
		default_currency = payload["currency"]
	else:
		company = payload["company"]
		default_currency = payload["currency"]
		settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
		should_post_gl = (
			bool(cint(payload.get("post_gl")))
			if payload.get("post_gl") is not None
			else bool(cint(settings.post_gl_on_manual_issue))
		)
		resolved_offset = (
			_resolve_migration_offset_account(company, payload.get("offset_account"))
			if should_post_gl or cstr(payload.get("offset_account")).strip()
			else None
		)
		parsed_rows = parse_migration_csv(payload.get("csv_content"))
		valid_rows, errors = _validate_import_rows(parsed_rows, default_currency)
		batch = issue_batch(
			valid_rows,
			company=company,
			source="Bulk import",
			post_gl=1 if should_post_gl else 0,
			offset_account=resolved_offset,
			gl_remark_prefix="Gift card CSV migration import",
			default_note=_("Migrated via CSV import"),
		)
		download_token = None
		total_rows = len(parsed_rows)

	totals_by_currency = batch["totals_by_currency"]
	summary = _summarize_currency_totals(totals_by_currency, default_currency)
	created_names = [card["name"] for card in batch["cards"]]
	state = {
		"job_token": job_token,
		"mode": mode,
		"status": "completed",
		"total": total_rows,
		"processed": total_rows,
		"created_count": len(created_names),
		"skipped_count": len(errors),
		"total_amount": summary["amount"],
		"currency": summary["currency"],
		"unconverted_currencies": summary["unconverted_currencies"],
		"totals_by_currency": totals_by_currency,
		"journal_entry": batch["journal_entry"],
		"journal_entries": batch["journal_entries"],
		"download_token": download_token,
		"errors": errors,
		"gift_cards": _fetch_masked_cards(created_names),
	}
	save_job_state(job_token, state)
	return state


def _validate_generate_params(
	*,
	count: int | None,
	initial_value: float | None,
	currency: str | None,
	code_prefix: str | None,
	expires_on: str | None,
	note: str | None,
	post_gl: int | bool | None,
	offset_account: str | None,
) -> dict:
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	company = get_store_company()
	if not company:
		frappe.throw(_("Set a company in store settings before issuing gift cards."))

	batch_count = cint(count)
	if batch_count < 1 or batch_count > MAX_BULK_COUNT:
		frappe.throw(_("Batch count must be between 1 and {0}.").format(MAX_BULK_COUNT))

	resolved_currency = _validate_currency(currency or get_store_currency(company))
	precision = get_currency_precision(resolved_currency)
	amount = flt(initial_value, precision)
	if amount <= 0:
		frappe.throw(_("Initial value must be greater than zero."))
	if flt(settings.max_issue_amount) > 0 and amount > flt(settings.max_issue_amount):
		frappe.throw(
			_("Gift card amount cannot exceed the maximum issue limit of {0}.").format(
				flt(settings.max_issue_amount, precision)
			)
		)

	clean_prefix = validate_code_prefix(code_prefix)
	resolved_expiry = resolve_expiry_date(expires_on, settings)
	resolved_post_gl = (
		bool(cint(post_gl)) if post_gl is not None else bool(cint(settings.post_gl_on_manual_issue))
	)
	resolved_offset = validate_active_offset_account(offset_account, company) if offset_account else None

	return {
		"company": company,
		"count": batch_count,
		"initial_value": amount,
		"currency": resolved_currency,
		"code_prefix": clean_prefix,
		"expires_on": str(resolved_expiry) if resolved_expiry else None,
		"note": cstr(note).strip() or None,
		"post_gl": 1 if resolved_post_gl else 0,
		"offset_account": resolved_offset,
		"created_by": frappe.session.user,
	}


def _validate_import_params(
	*,
	csv_content: str | None,
	post_gl: int | bool | None,
	offset_account: str | None,
) -> dict:
	company = get_store_company()
	if not company:
		frappe.throw(_("Set a company in store settings before importing gift cards."))
	default_currency = get_store_currency(company)
	if cstr(offset_account).strip():
		validate_active_offset_account(offset_account, company)
	parsed_rows = parse_migration_csv(csv_content)
	return {
		"company": company,
		"currency": default_currency,
		"csv_content": csv_content,
		"post_gl": post_gl,
		"offset_account": offset_account,
		"total": len(parsed_rows),
	}


def _validate_import_rows(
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

	existing_hashes = _fetch_existing_hashes(candidate_hashes)
	valid_currencies = _fetch_valid_currencies(candidate_currencies)
	customer_lookup, ambiguous_customers = _fetch_customer_lookup(candidate_customers)
	today_date = getdate(today())

	seen_hashes: set[str] = set()
	valid_rows: list[dict] = []
	errors: list[dict] = []

	for row_number, record in parsed_rows:
		validated, error_message = _validate_single_import_row(
			record,
			default_currency=default_currency,
			today_date=today_date,
			existing_hashes=existing_hashes,
			seen_hashes=seen_hashes,
			valid_currencies=valid_currencies,
			customer_lookup=customer_lookup,
			ambiguous_customers=ambiguous_customers,
		)
		if error_message:
			errors.append({"row": row_number, "message": error_message})
			continue
		seen_hashes.add(validated["code_hash"])
		valid_rows.append(validated)

	return valid_rows, errors


def _validate_single_import_row(
	record: dict[str, str],
	*,
	default_currency: str,
	today_date,
	existing_hashes: set[str],
	seen_hashes: set[str],
	valid_currencies: set[str],
	customer_lookup: dict[str, str],
	ambiguous_customers: set[str],
) -> tuple[dict | None, str | None]:
	normalized_code, code_error = validate_custom_code_error(record.get("code"))
	if code_error or not normalized_code:
		return None, code_error

	code_hash = hash_gift_card_code(normalized_code)
	if code_hash in seen_hashes:
		return None, _("Duplicate gift card code in CSV.")
	if code_hash in existing_hashes:
		return None, _("A gift card with this code already exists.")

	currency = cstr(record.get("currency")).strip().upper() or default_currency
	if currency not in valid_currencies:
		return None, _("Currency {0} does not exist.").format(currency)
	precision = get_currency_precision(currency)

	balance = _parse_positive_amount(record.get("balance"), precision)
	if balance is None:
		return None, _("Balance must be greater than zero.")

	raw_initial = cstr(record.get("initial_value")).strip()
	if raw_initial:
		initial_value = _parse_positive_amount(raw_initial, precision)
		if initial_value is None:
			return None, _("Initial value must be greater than zero.")
		if balance > initial_value:
			return None, _("Remaining balance cannot exceed initial value.")
	else:
		initial_value = balance

	expires_on, date_error = _parse_import_expiry(record.get("expires_on"), today_date)
	if date_error:
		return None, date_error

	raw_customer = cstr(record.get("customer")).strip()
	resolved_customer = None
	if raw_customer:
		if raw_customer in customer_lookup:
			resolved_customer = customer_lookup[raw_customer]
		elif raw_customer.lower() in ambiguous_customers:
			return None, _("Multiple customers match {0}. Use the customer ID instead.").format(raw_customer)
		else:
			resolved_customer = customer_lookup.get(raw_customer.lower())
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


def _resolve_migration_offset_account(company: str, offset_account: str | None = None) -> str:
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


def _summarize_currency_totals(totals_by_currency: list[dict], default_currency: str) -> dict:
	"""One currency keeps its own total. A mixed batch is converted, and says which currencies could not be."""
	currency = totals_by_currency[0]["currency"] if len(totals_by_currency) == 1 else default_currency
	return summarize_reporting_amounts(totals_by_currency, currency)


def _validate_currency(currency: str | None) -> str:
	code = cstr(currency).strip().upper()
	if not code or not frappe.db.exists("Currency", code):
		frappe.throw(_("Currency {0} does not exist.").format(code or ""))
	return code


def _store_bulk_csv(*, csv_text: str, filename: str, created_count: int, created_by: str) -> str:
	download_token = secrets.token_urlsafe(24)
	frappe.cache.set_value(
		f"{CSV_CACHE_PREFIX}{download_token}",
		{
			"csv": csv_text,
			"filename": filename,
			"created_count": created_count,
			"created_by": created_by,
		},
		expires_in_sec=CSV_DOWNLOAD_TTL_SECONDS,
	)
	return download_token


def _build_queued_job_state(job_token: str, mode: str, total: int, currency: str) -> dict:
	return {
		"job_token": job_token,
		"mode": mode,
		"status": "queued",
		"total": total,
		"processed": 0,
		"created_count": 0,
		"skipped_count": 0,
		"total_amount": 0.0,
		"currency": currency,
		"unconverted_currencies": [],
		"totals_by_currency": [],
		"journal_entry": None,
		"journal_entries": [],
		"download_token": None,
		"errors": [],
		"gift_cards": [],
	}


def save_job_state(job_token: str, state: dict) -> None:
	frappe.cache.set_value(
		f"{JOB_CACHE_PREFIX}{job_token}",
		state,
		expires_in_sec=JOB_STATE_TTL_SECONDS,
	)


def load_job_state(job_token: str) -> dict | None:
	return frappe.cache.get_value(f"{JOB_CACHE_PREFIX}{job_token}", expires=True, use_local_cache=False)


def _render_generated_csv(rows: list[list[str]]) -> str:
	buffer = io.StringIO()
	writer = csv.writer(buffer, lineterminator="\r\n")
	writer.writerow(["card_id", "code", "initial_value", "currency", "expires_on", "note"])
	writer.writerows(rows)
	return buffer.getvalue()


def _sanitize_csv_cell(value: str) -> str:
	text = cstr(value)
	return f"'{text}" if text and text[0] in FORMULA_PREFIXES else text


def _fetch_masked_cards(card_names: list[str]) -> list[dict]:
	if not card_names:
		return []
	rows = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={"name": ("in", card_names)},
		fields=list(SAFE_CARD_FIELDS),
	)
	by_name = {row.name: serialize_gift_card(row) for row in rows}
	return [by_name[name] for name in card_names if name in by_name]


def _map_csv_headers(raw_headers: list[str]) -> dict[str, int]:
	mapping: dict[str, int] = {}
	for index, header in enumerate(raw_headers):
		key = HEADER_CLEAN_PATTERN.sub("_", cstr(header).strip().lower()).strip("_")
		canonical = COLUMN_ALIASES.get(key)
		if canonical and canonical not in mapping:
			mapping[canonical] = index
	return mapping


def _parse_positive_amount(raw: str | None, precision: int = 2) -> float | None:
	text = cstr(raw).strip().replace(",", "")
	if not text:
		return None
	try:
		numeric = float(text)
	except ValueError:
		return None
	if not math.isfinite(numeric):
		return None
	rounded = flt(numeric, precision)
	return rounded if rounded > 0 else None


def _parse_import_expiry(raw: str | None, today_date) -> tuple[datetime.date | None, str | None]:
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


def _fetch_existing_hashes(hashes: list[str]) -> set[str]:
	if not hashes:
		return set()
	return set(
		frappe.get_all(GIFT_CARD_DOCTYPE, filters={"code_hash": ("in", list(set(hashes)))}, pluck="code_hash")
	)


def _fetch_valid_currencies(currencies: set[str]) -> set[str]:
	if not currencies:
		return set()
	return set(frappe.get_all("Currency", filters={"name": ("in", list(currencies))}, pluck="name"))


def _fetch_customer_lookup(raw_customers: set[str]) -> tuple[dict[str, str], set[str]]:
	if not raw_customers:
		return {}, set()
	values = list(raw_customers)
	by_name = frappe.get_all("Customer", filters={"name": ("in", values)}, pluck="name")
	lookup = {name: name for name in by_name}
	ambiguous: set[str] = set()
	remaining_emails = list({value.lower() for value in values if value not in lookup})
	if remaining_emails:
		from frappe.query_builder.functions import Lower

		customer = frappe.qb.DocType("Customer")
		by_email = (
			frappe.qb.from_(customer)
			.select(customer.name, customer.email_id)
			.where(Lower(customer.email_id).isin(remaining_emails))
			.run(as_dict=True)
		)
		matches_by_email: dict[str, set[str]] = {}
		for row in by_email:
			normalized = cstr(row.email_id).strip().lower()
			if normalized:
				matches_by_email.setdefault(normalized, set()).add(row.name)
		for normalized, names in matches_by_email.items():
			if len(names) > 1:
				ambiguous.add(normalized)
			else:
				lookup[normalized] = next(iter(names))
	return lookup, ambiguous
