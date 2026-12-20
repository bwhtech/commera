# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt
"""Background variant generation on the long queue with realtime Socket.IO progress."""

import frappe
from frappe import _
from frappe.utils.background_jobs import get_job_status
from frappe.utils.data import cstr, flt
from rq.job import JobStatus

ASYNC_VARIANT_THRESHOLD = 50
VARIANT_REALTIME_EVENT = "commera_variant_progress"
JOB_TIMEOUT = 60 * 60
STATUS_TTL_SECONDS = 24 * 60 * 60
COMMIT_CHUNK_SIZE = 20
LIVE_JOB_STATUSES = (JobStatus.QUEUED, JobStatus.STARTED, JobStatus.DEFERRED, JobStatus.SCHEDULED)


def enqueue_product_variants(
	*,
	item_template: str,
	configurator_name: str,
	attributes: list[str],
	wanted: dict,
	replaced_codes: list[str],
	total_to_create: int,
	price: float | str | None = None,
	sale_price: float | str | None = None,
	mode: str = "options",
) -> dict:
	"""Queue variant generation on the long queue and publish initial progress."""
	check_no_active_variant_job(item_template)
	job_id = f"commera-variants-{frappe.generate_hash(length=12)}"
	notify_user = frappe.session.user
	progress = make_progress(
		job_id=job_id,
		item_template=item_template,
		total=total_to_create,
		notify_user=notify_user,
	)
	set_active_job(item_template, job_id)
	set_status(job_id, progress, publish=False)

	frappe.enqueue(
		"commera.catalog.variant_jobs.run_product_variants_job",
		queue="long",
		timeout=JOB_TIMEOUT,
		job_id=job_id,
		enqueue_after_commit=True,
		variant_job_id=job_id,
		item_template=item_template,
		configurator_name=configurator_name,
		attributes=list(attributes),
		wanted_rows=[list(values) for values in wanted.values()],
		replaced_codes=list(replaced_codes),
		total_to_create=total_to_create,
		price=price,
		sale_price=sale_price,
		mode=mode,
		notify_user=notify_user,
	)
	return {
		"name": item_template,
		"item_template": item_template,
		"queued": True,
		"job_id": job_id,
		"total": total_to_create,
	}


def get_variant_job_status(job_id: str) -> dict:
	progress = frappe.cache.get_value(status_key(job_id))
	if not progress:
		frappe.throw(_("Variant job not found."), frappe.DoesNotExistError)

	item_template = progress.get("item_template")
	if progress.get("user") != frappe.session.user:
		frappe.has_permission("Item", doc=item_template, ptype="read", throw=True)

	if progress["status"] in ("queued", "running") and get_job_status(job_id) not in LIVE_JOB_STATUSES:
		# Re-read once in case the worker finished and updated cache between reads.
		latest = frappe.cache.get_value(status_key(job_id))
		if latest and latest["status"] not in ("queued", "running"):
			return public_progress(latest)
		progress = {
			**progress,
			"status": "failed",
			"stage": "failed",
			"error": _("Variant creation stopped unexpectedly. Please try again."),
		}

	return public_progress(progress)


def get_active_variant_job(item_template: str) -> dict | None:
	job_id = frappe.cache.get_value(active_job_key(item_template))
	if not job_id:
		return None
	progress = frappe.cache.get_value(status_key(job_id))
	if not progress or progress["status"] not in ("queued", "running"):
		return None
	if get_job_status(job_id) not in LIVE_JOB_STATUSES:
		return None
	return public_progress(progress)


def check_no_active_variant_job(item_template: str) -> None:
	if get_active_variant_job(item_template):
		frappe.throw(
			_(
				"Variants for this product are still being created. Wait for it to finish before editing options again."
			)
		)


def run_product_variants_job(
	*,
	variant_job_id: str,
	item_template: str,
	configurator_name: str,
	attributes: list[str],
	wanted_rows: list[list[str]],
	replaced_codes: list[str],
	total_to_create: int,
	price: float | str | None = None,
	sale_price: float | str | None = None,
	mode: str = "options",
	notify_user: str | None = None,
) -> dict:
	from commera.catalog.options import set_product_variants
	from commera.catalog.pricing import apply_variant_prices
	from commera.catalog.variants import get_combination_key
	from commera.plugin_events import add_changed_products

	user = notify_user or frappe.session.user
	progress = make_progress(
		job_id=variant_job_id,
		item_template=item_template,
		total=total_to_create,
		notify_user=user,
		status="running",
		stage="variants",
	)
	set_status(variant_job_id, progress)

	wanted = {get_combination_key(tuple(values)): tuple(values) for values in wanted_rows}
	configurator = frappe.db.get_value(
		"Style Attribute Configurator", configurator_name, ["name", "item_attribute"], as_dict=True
	)
	if not configurator:
		return fail_job(variant_job_id, item_template, progress, _("Product configurator not found."))

	def on_item_progress(done: int, total: int) -> None:
		progress["done"] = done
		progress["total"] = total
		progress["stage"] = "variants"
		progress["percent"] = compute_percent("variants", done, total)
		set_status(variant_job_id, progress)

	def on_page_progress(done: int, total: int) -> None:
		progress["stage"] = "pages"
		progress["percent"] = compute_percent("pages", done, total)
		set_status(variant_job_id, progress)

	def on_pricing_start() -> None:
		progress["stage"] = "pricing"
		progress["percent"] = 90
		set_status(variant_job_id, progress)

	try:
		result = set_product_variants(
			item_template,
			configurator,
			attributes,
			wanted,
			replaced_codes,
			on_item_progress=on_item_progress,
			on_page_progress=on_page_progress,
			on_pricing_start=on_pricing_start,
			commit_chunk_size=COMMIT_CHUNK_SIZE,
			allow_background_pricing=False,
		)
		if mode == "create" and (flt(price) > 0 or flt(sale_price) > 0):
			on_pricing_start()
			apply_variant_prices(
				item_template,
				default_rate=price,
				sale_rate=sale_price,
				allow_background=False,
				commit_in_chunks=True,
			)
		elif mode == "options":
			add_changed_products([item_template], "options")

		# nosemgrep: frappe-manual-commit  # job only — flush final worker work before notifying client
		frappe.db.commit()
		progress.update(
			{
				"status": "done",
				"stage": "done",
				"done": progress["total"],
				"percent": 100,
				"created": result["created"],
				"disabled": result["disabled"],
				"restored": result["restored"],
				"error": None,
			}
		)
		clear_active_job(item_template, variant_job_id)
		set_status(variant_job_id, progress)
		return public_progress(progress)
	except Exception as exc:
		frappe.db.rollback()
		frappe.log_error(title=f"Commera variant job failed: {item_template}")
		return fail_job(variant_job_id, item_template, progress, cstr(exc) or _("Could not create variants."))


def fail_job(job_id: str, item_template: str, progress: dict, error_text: str) -> dict:
	progress.update({"status": "failed", "stage": "failed", "error": error_text})
	clear_active_job(item_template, job_id)
	set_status(job_id, progress)
	return public_progress(progress)


def compute_percent(stage: str, done: int, total: int) -> int:
	ratio = min(1.0, done / total) if total > 0 else 1.0
	if stage == "variants":
		return min(80, round(ratio * 80))
	if stage == "pages":
		return 80 + min(10, round(ratio * 10))
	return 95


def make_progress(
	*,
	job_id: str,
	item_template: str,
	total: int,
	notify_user: str,
	status: str = "queued",
	stage: str = "queued",
) -> dict:
	return {
		"job_id": job_id,
		"item_template": item_template,
		"user": notify_user,
		"status": status,
		"stage": stage,
		"done": 0,
		"total": total,
		"percent": 0,
		"created": 0,
		"disabled": 0,
		"restored": 0,
		"error": None,
	}


def public_progress(progress: dict) -> dict:
	return {key: value for key, value in progress.items() if key != "user"}


def set_status(job_id: str, progress: dict, *, publish: bool = True) -> None:
	frappe.cache.set_value(status_key(job_id), progress, expires_in_sec=STATUS_TTL_SECONDS)
	if publish:
		frappe.publish_realtime(
			VARIANT_REALTIME_EVENT,
			public_progress(progress),
			user=progress.get("user") or frappe.session.user,
		)


def status_key(job_id: str) -> str:
	return f"commera:variant_job:{job_id}"


def active_job_key(item_template: str) -> str:
	return f"commera:variant_job_active:{item_template}"


def set_active_job(item_template: str, job_id: str) -> None:
	frappe.cache.set_value(active_job_key(item_template), job_id, expires_in_sec=JOB_TIMEOUT)


def clear_active_job(item_template: str | None, job_id: str) -> None:
	if not item_template:
		return
	if frappe.cache.get_value(active_job_key(item_template)) == job_id:
		frappe.cache.delete_value(active_job_key(item_template))
