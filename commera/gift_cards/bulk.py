# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Bulk gift card batch generation and single-use Redis CSV export."""

from __future__ import annotations

import csv
import io
import secrets

import frappe
from frappe import _
from frappe.utils.data import cint, cstr, flt, today

from commera.gift_cards.accounting import (
	SETTINGS_DOCTYPE,
	ensure_gift_card_accounting,
	validate_active_offset_account,
)
from commera.gift_cards.codes import (
	generate_gift_card_code,
	generate_public_token,
	get_last_characters,
	hash_gift_card_code,
	validate_code_prefix,
)
from commera.gift_cards.csv_import import execute_csv_migration_import, parse_migration_csv
from commera.gift_cards.gl import post_batch_issue_journal_entry
from commera.gift_cards.ledger import STATUS_ACTIVE, append_transaction
from commera.gift_cards.queries import GIFT_CARD_DOCTYPE, SAFE_CARD_FIELDS, serialize_gift_card
from commera.gift_cards.service import MAX_CODE_GENERATION_ATTEMPTS, resolve_expiry_date
from commera.store_config import get_store_company, get_store_currency

MAX_BULK_COUNT = 1000
SYNC_BATCH_THRESHOLD = 50
CSV_DOWNLOAD_TTL_SECONDS = 900
JOB_STATE_TTL_SECONDS = 3600
CSV_CACHE_PREFIX = "gc_bulk_csv:"
JOB_CACHE_PREFIX = "gc_bulk_job:"
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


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
) -> dict:
	resolved_mode = cstr(mode or "generate").strip().lower()
	if resolved_mode == "import":
		return start_csv_import(
			csv_content=csv_content,
			post_gl=post_gl,
			offset_account=offset_account,
			run_in_background=run_in_background,
		)
	if resolved_mode != "generate":
		frappe.throw(_("Unsupported bulk gift card mode: {0}.").format(mode))
	return start_bulk_generate(
		count=count,
		initial_value=initial_value,
		currency=currency,
		code_prefix=code_prefix,
		expires_on=expires_on,
		note=note,
		post_gl=post_gl,
		offset_account=offset_account,
		run_in_background=run_in_background,
	)


def start_bulk_generate(
	*,
	count: int | None,
	initial_value: float | None,
	currency: str | None = None,
	code_prefix: str | None = None,
	expires_on: str | None = None,
	note: str | None = None,
	post_gl: int | bool | None = None,
	offset_account: str | None = None,
	run_in_background: int | bool | None = None,
) -> dict:
	params = validate_generate_params(
		count=count,
		initial_value=initial_value,
		currency=currency,
		code_prefix=code_prefix,
		expires_on=expires_on,
		note=note,
		post_gl=post_gl,
		offset_account=offset_account,
	)
	job_token = secrets.token_urlsafe(24)
	should_queue = (
		bool(cint(run_in_background))
		if run_in_background is not None
		else params["count"] > SYNC_BATCH_THRESHOLD
	)
	if should_queue:
		state = build_queued_job_state(job_token, "generate", params["count"], params["currency"])
		save_job_state(job_token, state)
		frappe.enqueue(
			"commera.gift_cards.bulk.run_bulk_generate_job",
			queue="long",
			enqueue_after_commit=True,
			job_token=job_token,
			payload=params,
		)
		return state

	return execute_bulk_generate(job_token, params)


def start_csv_import(
	*,
	csv_content: str | None,
	post_gl: int | bool | None = None,
	offset_account: str | None = None,
	run_in_background: int | bool | None = None,
) -> dict:
	company = get_store_company()
	if not company:
		frappe.throw(_("Set a company in store settings before importing gift cards."))
	default_currency = get_store_currency(company)
	if cstr(offset_account).strip():
		validate_active_offset_account(offset_account, company)
	parsed_rows = parse_migration_csv(csv_content)
	job_token = secrets.token_urlsafe(24)
	should_queue = (
		bool(cint(run_in_background))
		if run_in_background is not None
		else len(parsed_rows) > SYNC_BATCH_THRESHOLD
	)
	if should_queue:
		state = build_queued_job_state(job_token, "import", len(parsed_rows), default_currency)
		save_job_state(job_token, state)
		frappe.enqueue(
			"commera.gift_cards.bulk.run_csv_import_job",
			queue="long",
			enqueue_after_commit=True,
			job_token=job_token,
			payload={
				"csv_content": csv_content,
				"post_gl": post_gl,
				"offset_account": offset_account,
				"total": len(parsed_rows),
				"currency": default_currency,
			},
		)
		return state

	return execute_csv_migration_import(
		job_token,
		csv_content=csv_content,
		post_gl=post_gl,
		offset_account=offset_account,
	)


def run_csv_import_job(*, job_token: str, payload: dict) -> dict:
	try:
		state = load_job_state(job_token) or build_queued_job_state(
			job_token, "import", cint(payload.get("total")), cstr(payload.get("currency"))
		)
		state["status"] = "running"
		save_job_state(job_token, state)
		return execute_csv_migration_import(
			job_token,
			csv_content=payload.get("csv_content"),
			post_gl=payload.get("post_gl"),
			offset_account=payload.get("offset_account"),
		)
	except Exception as exc:
		failed = {
			"job_token": job_token,
			"mode": "import",
			"status": "failed",
			"error": cstr(exc),
			"created_count": 0,
			"skipped_count": 0,
			"total": cint(payload.get("total")),
			"processed": 0,
		}
		save_job_state(job_token, failed)
		raise


def run_bulk_generate_job(*, job_token: str, payload: dict) -> dict:
	try:
		state = load_job_state(job_token) or build_queued_job_state(
			job_token, "generate", cint(payload.get("count")), cstr(payload.get("currency"))
		)
		state["status"] = "running"
		save_job_state(job_token, state)
		return execute_bulk_generate(job_token, payload)
	except Exception as exc:
		failed = {
			"job_token": job_token,
			"mode": "generate",
			"status": "failed",
			"error": cstr(exc),
			"created_count": 0,
			"skipped_count": 0,
			"total": cint(payload.get("count")),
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
	cache_key = f"{CSV_CACHE_PREFIX}{token}"
	with frappe.cache.lock(f"lock:{cache_key}", timeout=5):
		payload = frappe.cache.get_value(cache_key, expires=True, use_local_cache=False)
		if not payload:
			frappe.throw(_("This CSV download link has expired or has already been used."))
		owner = payload.get("created_by")
		if owner and frappe.session.user not in (owner, "Administrator"):
			frappe.throw(_("You do not have permission to download this CSV."), frappe.PermissionError)
		frappe.cache.delete_value(cache_key)

	return {
		"filename": payload["filename"],
		"csv": payload["csv"],
		"created_count": payload["created_count"],
	}


def execute_bulk_generate(job_token: str, params: dict) -> dict:
	count = cint(params["count"])
	amount = flt(params["initial_value"], 2)
	company = params["company"]
	currency = params["currency"]
	prefix = params["code_prefix"]
	expires_on = params["expires_on"]
	note = params["note"]
	post_gl = bool(cint(params["post_gl"]))
	offset_account = params["offset_account"]
	created_by = params["created_by"]

	created_names: list[str] = []
	csv_rows: list[list[str]] = []
	seen_hashes: set[str] = set()

	for _index in range(count):
		plaintext_code, code_hash, last_characters = generate_unique_batch_code(prefix, seen_hashes)
		seen_hashes.add(code_hash)
		card = frappe.get_doc(
			{
				"doctype": GIFT_CARD_DOCTYPE,
				"code_hash": code_hash,
				"code_secret": plaintext_code,
				"last_characters": last_characters,
				"public_token": generate_public_token(),
				"status": STATUS_ACTIVE,
				"source": "Manual",
				"company": company,
				"currency": currency,
				"initial_value": amount,
				"balance": amount,
				"reserved_amount": 0.0,
				"expires_on": expires_on,
				"note": note,
			}
		)
		card.insert()
		created_names.append(card.name)
		csv_rows.append(
			[
				card.name,
				plaintext_code,
				f"{amount:.2f}",
				currency,
				cstr(expires_on or ""),
				sanitize_csv_cell(note or ""),
			]
		)

	total_amount = flt(amount * count, 2)
	journal_entry = None
	if post_gl and total_amount > 0:
		ensure_gift_card_accounting(company)
		journal_entry = post_batch_issue_journal_entry(
			company,
			total_amount,
			count,
			currency=currency,
			offset_account=offset_account,
			prefix="Bulk gift card generation",
			note=note,
		)
		frappe.db.set_value(
			GIFT_CARD_DOCTYPE,
			{"name": ("in", created_names)},
			"issue_journal_entry",
			journal_entry,
			update_modified=False,
		)

	for card_name in created_names:
		append_transaction(
			card_name,
			currency,
			transaction_type="Issue",
			amount=amount,
			balance_after=amount,
			journal_entry=journal_entry,
			note=note,
		)

	download_token = store_one_time_csv(
		csv_text=render_generated_csv(csv_rows),
		filename=f"gift-cards-{today()}-{count}.csv",
		created_count=count,
		created_by=created_by,
	)

	masked_cards = fetch_masked_cards(created_names)
	state = {
		"job_token": job_token,
		"mode": "generate",
		"status": "completed",
		"total": count,
		"processed": count,
		"created_count": count,
		"skipped_count": 0,
		"total_amount": total_amount,
		"currency": currency,
		"journal_entry": journal_entry,
		"download_token": download_token,
		"errors": [],
		"gift_cards": masked_cards,
	}
	save_job_state(job_token, state)
	return state


def validate_generate_params(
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

	amount = flt(initial_value, 2)
	if amount <= 0:
		frappe.throw(_("Initial value must be greater than zero."))
	if flt(settings.max_issue_amount) > 0 and amount > flt(settings.max_issue_amount):
		frappe.throw(
			_("Gift card amount cannot exceed the maximum issue limit of {0}.").format(
				flt(settings.max_issue_amount, 2)
			)
		)

	resolved_currency = validate_currency(currency or get_store_currency(company))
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


def generate_unique_batch_code(prefix: str, seen_hashes: set[str]) -> tuple[str, str, str]:
	for _attempt in range(MAX_CODE_GENERATION_ATTEMPTS):
		generated = generate_gift_card_code(prefix)
		code_hash = hash_gift_card_code(generated)
		if code_hash not in seen_hashes and not frappe.db.exists(GIFT_CARD_DOCTYPE, {"code_hash": code_hash}):
			return generated, code_hash, get_last_characters(generated)
	frappe.throw(_("Could not generate a unique gift card code. Please try again."))


def validate_currency(currency: str | None) -> str:
	code = cstr(currency).strip().upper()
	if not code or not frappe.db.exists("Currency", code):
		frappe.throw(_("Currency {0} does not exist.").format(code or ""))
	return code


def store_one_time_csv(*, csv_text: str, filename: str, created_count: int, created_by: str) -> str:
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


def build_queued_job_state(job_token: str, mode: str, total: int, currency: str) -> dict:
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
		"journal_entry": None,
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


def render_generated_csv(rows: list[list[str]]) -> str:
	buffer = io.StringIO()
	writer = csv.writer(buffer, lineterminator="\r\n")
	writer.writerow(["card_id", "code", "initial_value", "currency", "expires_on", "note"])
	writer.writerows(rows)
	return buffer.getvalue()


def sanitize_csv_cell(value: str) -> str:
	text = cstr(value)
	if text and text[0] in FORMULA_PREFIXES:
		return f"'{text}"
	return text


def fetch_masked_cards(card_names: list[str]) -> list[dict]:
	if not card_names:
		return []
	rows = frappe.get_all(
		GIFT_CARD_DOCTYPE,
		filters={"name": ("in", card_names)},
		fields=list(SAFE_CARD_FIELDS),
	)
	by_name = {row.name: serialize_gift_card(row) for row in rows}
	return [by_name[name] for name in card_names if name in by_name]
