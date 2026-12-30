# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt
"""Background variant generation on the long queue with realtime Socket.IO progress."""

import pickle

import frappe
from frappe import _
from frappe.utils.background_jobs import get_job_status
from frappe.utils.data import cstr, flt
from frappe.utils.redis_wrapper import DEFAULT_PICKLE_PROTOCOL
from rq.job import JobStatus

ASYNC_VARIANT_THRESHOLD = 50
VARIANT_REALTIME_EVENT = "commera_variant_progress"
JOB_TIMEOUT = 60 * 60
RESERVATION_TTL_SECONDS = 5 * 60
STATUS_TTL_SECONDS = 24 * 60 * 60
ACTIVE_KEY_TTL_SECONDS = STATUS_TTL_SECONDS - 60
COMMIT_CHUNK_SIZE = 20
LIVE_JOB_STATUSES = (JobStatus.QUEUED, JobStatus.STARTED, JobStatus.DEFERRED, JobStatus.SCHEDULED)
COMPARE_AND_DELETE_LUA = (
	"if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"
)
COMPARE_AND_SWAP_LUA = (
	"if redis.call('get', KEYS[1]) == ARGV[1] then "
	"redis.call('set', KEYS[1], ARGV[2], 'EX', tonumber(ARGV[3])) return 1 else return 0 end"
)


def get_local_sync_locks() -> dict[str, str]:
	locks = getattr(frappe.local, "_commera_sync_variant_locks", None)
	if locks is None:
		locks = {}
		frappe.local._commera_sync_variant_locks = locks
	return locks


def reserve_variant_job(item_template: str) -> tuple[str, str | None, bool]:
	"""Atomically claim the per-product variant job slot; returns (job_id, displaced_failed_id, is_reentrant)."""
	item_template = cstr(item_template)
	local_locks = get_local_sync_locks()
	existing_local = local_locks.get(item_template)
	if existing_local and get_cached_value(active_job_key(item_template)) == existing_local:
		return existing_local, None, True

	job_id = f"commera-variants-{frappe.generate_hash(length=12)}"
	displaced_failed_id = None

	if not try_acquire_active_key(item_template, job_id, RESERVATION_TTL_SECONDS):
		existing_job_id = get_cached_value(active_job_key(item_template))
		if existing_job_id and is_job_still_active(existing_job_id):
			frappe.throw(
				_(
					"Variants for this product are still being created. Wait for it to finish before editing options again."
				)
			)
		if existing_job_id:
			existing_progress = get_cached_value(status_key(existing_job_id))
			if existing_progress and existing_progress.get("status") != "done":
				displaced_failed_id = existing_job_id
			if not try_swap_active_key(item_template, existing_job_id, job_id, RESERVATION_TTL_SECONDS):
				frappe.throw(
					_(
						"Variants for this product are still being created. Wait for it to finish before editing options again."
					)
				)
		elif not try_acquire_active_key(item_template, job_id, RESERVATION_TTL_SECONDS):
			frappe.throw(
				_(
					"Variants for this product are still being created. Wait for it to finish before editing options again."
				)
			)

	reservation = make_progress(
		job_id=job_id,
		item_template=item_template,
		total=0,
		notify_user=frappe.session.user,
		status="reserving",
		stage="queued",
	)
	set_status(job_id, reservation, publish=False)
	frappe.db.after_rollback.add(lambda: restore_or_release_job(item_template, job_id, displaced_failed_id))
	return job_id, displaced_failed_id, False


def hold_sync_variant_lock(item_template: str, job_id: str) -> None:
	"""Keep a synchronous option edit's lock until commit or rollback while allowing same-transaction re-entry."""
	item_template = cstr(item_template)
	local_locks = get_local_sync_locks()
	if local_locks.get(item_template) == job_id:
		return
	local_locks[item_template] = job_id

	def release_on_commit() -> None:
		# Skip if a later async edit in the same transaction took over this reservation.
		if get_local_sync_locks().get(item_template) == job_id:
			get_local_sync_locks().pop(item_template, None)
			release_variant_job(item_template, job_id)

	frappe.db.after_commit.add(release_on_commit)


def restore_or_release_job(item_template: str | None, job_id: str, displaced_failed_id: str | None) -> None:
	if not item_template:
		return
	item_template = cstr(item_template)
	if get_local_sync_locks().get(item_template) == job_id:
		get_local_sync_locks().pop(item_template, None)
	if displaced_failed_id:
		try_swap_active_key(item_template, job_id, displaced_failed_id, ACTIVE_KEY_TTL_SECONDS)
	else:
		compare_and_delete_active_key(item_template, job_id)


def release_variant_job(item_template: str | None, job_id: str) -> None:
	if not item_template:
		return
	item_template = cstr(item_template)
	if get_local_sync_locks().get(item_template) == job_id:
		get_local_sync_locks().pop(item_template, None)
	compare_and_delete_active_key(item_template, job_id)


def enqueue_product_variants(
	*,
	item_template: str,
	configurator_name: str,
	attributes: list[str],
	wanted: dict,
	switch_to_attribute: str | None = None,
	total_to_create: int,
	price: float | str | None = None,
	sale_price: float | str | None = None,
	mode: str = "options",
	reservation_id: str | None = None,
) -> dict:
	"""Queue variant generation on the long queue and store retry metadata."""
	item_template = cstr(item_template)
	if reservation_id:
		job_id = reservation_id
	else:
		job_id, _displaced, _reentrant = reserve_variant_job(item_template)

	# Handing off to the long queue transfers lock ownership away from any sync transaction guard.
	if get_local_sync_locks().get(item_template) == job_id:
		get_local_sync_locks().pop(item_template, None)

	notify_user = frappe.session.user
	wanted_rows = [list(values) for values in wanted.values()]
	payload = {
		"item_template": item_template,
		"configurator_name": configurator_name,
		"attributes": list(attributes),
		"wanted_rows": wanted_rows,
		"switch_to_attribute": switch_to_attribute,
		"total_to_create": total_to_create,
		"price": price,
		"sale_price": sale_price,
		"mode": mode,
	}
	frappe.cache.set_value(payload_key(job_id), payload, expires_in_sec=STATUS_TTL_SECONDS)

	progress = make_progress(
		job_id=job_id,
		item_template=item_template,
		total=total_to_create,
		notify_user=notify_user,
		status="reserving",
		stage="queued",
		can_retry=True,
	)
	set_status(job_id, progress, publish=False)

	frappe.enqueue(
		"commera.catalog.variant_jobs.run_product_variants_job",
		queue="long",
		timeout=JOB_TIMEOUT,
		job_id=job_id,
		enqueue_after_commit=True,
		variant_job_id=job_id,
		notify_user=notify_user,
		**payload,
	)
	# Runs after enqueue_after_commit pushes to RQ so status flips to queued only once RQ holds the job.
	frappe.db.after_commit.add(lambda: mark_job_queued(item_template, job_id))

	return {
		"name": item_template,
		"item_template": item_template,
		"queued": True,
		"job_id": job_id,
		"total": total_to_create,
	}


def mark_job_queued(item_template: str, job_id: str) -> None:
	current = get_cached_value(status_key(job_id))
	if not current or current.get("status") != "reserving":
		return
	set_active_job(item_template, job_id, ttl=ACTIVE_KEY_TTL_SECONDS)
	set_status(job_id, {**current, "status": "queued", "stage": "queued"}, publish=False)


def retry_variant_job_run(job_id: str) -> dict:
	"""Re-enqueue a failed or interrupted variant job if it is still the product's current job."""
	from commera.catalog.pricing import require_variant_pricing_permissions

	progress = get_cached_value(status_key(job_id))
	payload = get_cached_value(payload_key(job_id))
	if not progress or not payload:
		frappe.throw(_("Variant job not found."), frappe.DoesNotExistError)

	item_template = payload["item_template"]
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)
	if flt(payload.get("price")) > 0 or flt(payload.get("sale_price")) > 0:
		require_variant_pricing_permissions(item_template)

	if not frappe.db.exists("Item", item_template):
		frappe.throw(_("Product {0} not found").format(item_template), frappe.DoesNotExistError)

	if progress["status"] == "done":
		frappe.throw(_("This variant job has already finished."))
	if is_job_still_active(job_id):
		frappe.throw(
			_(
				"Variants for this product are still being created. Wait for it to finish before editing options again."
			)
		)

	# Claim the slot atomically only if this failed job is still current.
	new_job_id = f"commera-variants-{frappe.generate_hash(length=12)}"
	if not try_swap_active_key(item_template, job_id, new_job_id, RESERVATION_TTL_SECONDS):
		frappe.throw(
			_("This failed job is no longer current. Refresh the product to see its latest options.")
		)

	reservation = make_progress(
		job_id=new_job_id,
		item_template=item_template,
		total=0,
		notify_user=frappe.session.user,
		status="reserving",
		stage="queued",
	)
	set_status(new_job_id, reservation, publish=False)
	frappe.db.after_rollback.add(lambda: restore_or_release_job(item_template, new_job_id, job_id))

	from commera.catalog.options import get_variant_items_by_combination
	from commera.catalog.variants import get_combination_key

	handed_off = False
	try:
		wanted = {get_combination_key(tuple(values)): tuple(values) for values in payload["wanted_rows"]}
		items_by_key = get_variant_items_by_combination(item_template, payload["attributes"])
		remaining_to_create = sum(1 for key in wanted if key not in items_by_key)

		response = enqueue_product_variants(
			item_template=item_template,
			configurator_name=payload["configurator_name"],
			attributes=payload["attributes"],
			wanted=wanted,
			switch_to_attribute=payload.get("switch_to_attribute"),
			total_to_create=remaining_to_create,
			price=payload.get("price"),
			sale_price=payload.get("sale_price"),
			mode=payload.get("mode", "options"),
			reservation_id=new_job_id,
		)
		handed_off = True
		return response
	finally:
		if not handed_off:
			restore_or_release_job(item_template, new_job_id, job_id)


def get_variant_job_status(job_id: str) -> dict:
	progress = get_cached_value(status_key(job_id))
	if not progress:
		frappe.throw(_("Variant job not found."), frappe.DoesNotExistError)

	item_template = progress.get("item_template")
	if progress.get("user") != frappe.session.user:
		frappe.has_permission("Item", doc=item_template, ptype="read", throw=True)

	return resolve_public_status(job_id, progress)


def get_active_variant_job(item_template: str) -> dict | None:
	job_id = get_cached_value(active_job_key(cstr(item_template)))
	if not job_id:
		return None
	progress = get_cached_value(status_key(job_id))
	if not progress or progress["status"] == "done":
		return None
	resolved = resolve_public_status(job_id, progress)
	if resolved["status"] == "done":
		return None
	return resolved


def fallback_failure_message(can_retry: bool) -> str:
	if can_retry:
		return _("Could not finish updating variants. Completed changes were kept — retry to finish.")
	return _(
		"Could not finish updating variants. Completed changes were kept. Open Edit options to try again."
	)


def resolve_public_status(job_id: str, progress: dict) -> dict:
	item_template = progress.get("item_template")
	if progress["status"] == "reserving":
		if get_cached_value(active_job_key(cstr(item_template))) == job_id:
			return public_progress({**progress, "status": "queued", "stage": "queued", "can_retry": False})
		can_retry = is_job_retryable(job_id, item_template)
		return public_progress(
			{
				**progress,
				"status": "failed",
				"stage": "failed",
				"can_retry": can_retry,
				"error": fallback_failure_message(can_retry),
			}
		)

	if progress["status"] in ("queued", "running") and get_job_status(job_id) not in LIVE_JOB_STATUSES:
		# Uncached re-read catches a worker update that landed between the first read and RQ check.
		latest = get_cached_value(status_key(job_id))
		if latest and latest["status"] not in ("queued", "running", "reserving"):
			return resolve_public_status(job_id, latest)
		can_retry = is_job_retryable(job_id, item_template)
		return public_progress(
			{
				**progress,
				"status": "failed",
				"stage": "failed",
				"can_retry": can_retry,
				"error": fallback_failure_message(can_retry),
			}
		)

	if progress["status"] == "failed":
		can_retry = is_job_retryable(job_id, item_template)
		error = progress.get("error")
		if not can_retry and error == fallback_failure_message(True):
			error = fallback_failure_message(False)
		return public_progress({**progress, "can_retry": can_retry, "error": error})

	return public_progress({**progress, "can_retry": False})


def is_job_retryable(job_id: str, item_template: str | None) -> bool:
	return bool(
		item_template
		and get_cached_value(active_job_key(cstr(item_template))) == job_id
		and get_cached_value(payload_key(job_id))
	)


def run_product_variants_job(
	*,
	variant_job_id: str,
	item_template: str,
	configurator_name: str,
	attributes: list[str],
	wanted_rows: list[list[str]],
	switch_to_attribute: str | None = None,
	total_to_create: int,
	price: float | str | None = None,
	sale_price: float | str | None = None,
	mode: str = "options",
	notify_user: str | None = None,
) -> dict:
	from commera.catalog.options import set_product_variants
	from commera.catalog.variants import get_combination_key
	from commera.events.catalog_events import add_changed_products

	user = notify_user or frappe.session.user
	progress = make_progress(
		job_id=variant_job_id,
		item_template=item_template,
		total=total_to_create,
		notify_user=user,
		status="running",
		stage="variants" if total_to_create else "pages",
		can_retry=True,
	)
	set_active_job(item_template, variant_job_id, ttl=ACTIVE_KEY_TTL_SECONDS)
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
		set_active_job(item_template, variant_job_id, ttl=ACTIVE_KEY_TTL_SECONDS)
		set_status(variant_job_id, progress)

	def on_pricing_progress(done: int, total: int) -> None:
		progress["stage"] = "pricing"
		progress["percent"] = compute_percent("pricing", done, total)
		set_active_job(item_template, variant_job_id, ttl=ACTIVE_KEY_TTL_SECONDS)
		set_status(variant_job_id, progress)

	def on_page_progress(done: int, total: int) -> None:
		progress["stage"] = "pages"
		progress["percent"] = compute_percent("pages", done, total)
		set_active_job(item_template, variant_job_id, ttl=ACTIVE_KEY_TTL_SECONDS)
		set_status(variant_job_id, progress)

	try:
		result = set_product_variants(
			item_template,
			configurator,
			attributes,
			wanted,
			switch_to_attribute,
			price=price,
			sale_price=sale_price,
			mode=mode,
			on_item_progress=on_item_progress,
			on_pricing_progress=on_pricing_progress,
			on_page_progress=on_page_progress,
			commit_chunk_size=COMMIT_CHUNK_SIZE,
			allow_background_pricing=False,
		)
		if mode == "options":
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
				"can_retry": False,
				"error": None,
			}
		)
		release_variant_job(item_template, variant_job_id)
		frappe.cache.delete_value(payload_key(variant_job_id))
		set_status(variant_job_id, progress)
		return public_progress(progress)
	except Exception as exc:
		frappe.db.rollback()
		frappe.log_error(title=f"Commera variant job failed: {item_template}")
		can_retry = bool(get_cached_value(payload_key(variant_job_id)))
		error_text = (
			cstr(exc)
			if isinstance(exc, frappe.ValidationError) and cstr(exc)
			else fallback_failure_message(can_retry)
		)
		return fail_job(variant_job_id, item_template, progress, error_text)


def fail_job(job_id: str, item_template: str, progress: dict, error_text: str) -> dict:
	progress.update(
		{
			"status": "failed",
			"stage": "failed",
			"can_retry": bool(get_cached_value(payload_key(job_id))),
			"error": error_text,
		}
	)
	# Keep active_job_key pointing to this failed job (non-blocking) so ProductDetail offers Retry.
	set_active_job(item_template, job_id, ttl=ACTIVE_KEY_TTL_SECONDS)
	set_status(job_id, progress)
	return public_progress(progress)


def compute_percent(stage: str, done: int, total: int) -> int:
	ratio = min(1.0, done / total) if total > 0 else 1.0
	if stage == "variants":
		return min(45, round(ratio * 45))
	if stage == "pricing":
		return 45 + min(40, round(ratio * 40))
	if stage == "pages":
		return 85 + min(14, round(ratio * 14))
	return 95


def make_progress(
	*,
	job_id: str,
	item_template: str,
	total: int,
	notify_user: str,
	status: str = "queued",
	stage: str = "queued",
	can_retry: bool = False,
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
		"can_retry": can_retry,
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


def get_cached_value(key: str):
	return frappe.cache.get_value(key, use_local_cache=False)


def is_job_still_active(job_id: str) -> bool:
	progress = get_cached_value(status_key(job_id))
	if not progress:
		return True
	if progress["status"] == "reserving":
		return True
	if progress["status"] in ("queued", "running"):
		return get_job_status(job_id) in LIVE_JOB_STATUSES
	return False


def try_acquire_active_key(item_template: str, job_id: str, ttl: int) -> bool:
	key = frappe.cache.make_key(active_job_key(item_template))
	serialized = pickle.dumps(job_id, protocol=DEFAULT_PICKLE_PROTOCOL)
	# nosemgrep: frappe-cache-breaks-multitenancy  # key is site-prefixed via make_key; set_value has no nx
	acquired = bool(frappe.cache.set(name=key, value=serialized, nx=True, ex=ttl))
	if acquired:
		frappe.local.cache[key] = job_id
	return acquired


def try_swap_active_key(item_template: str, expected_job_id: str, new_job_id: str, ttl: int) -> bool:
	key = frappe.cache.make_key(active_job_key(item_template))
	expected = pickle.dumps(expected_job_id, protocol=DEFAULT_PICKLE_PROTOCOL)
	replacement = pickle.dumps(new_job_id, protocol=DEFAULT_PICKLE_PROTOCOL)
	swapped = bool(frappe.cache.eval(COMPARE_AND_SWAP_LUA, 1, key, expected, replacement, ttl))
	if swapped:
		frappe.local.cache[key] = new_job_id
	return swapped


def compare_and_delete_active_key(item_template: str, expected_job_id: str) -> None:
	key = frappe.cache.make_key(active_job_key(item_template))
	serialized = pickle.dumps(expected_job_id, protocol=DEFAULT_PICKLE_PROTOCOL)
	deleted = frappe.cache.eval(COMPARE_AND_DELETE_LUA, 1, key, serialized)
	if deleted:
		frappe.local.cache.pop(key, None)


def status_key(job_id: str) -> str:
	return f"commera:variant_job:{job_id}"


def payload_key(job_id: str) -> str:
	return f"commera:variant_job_payload:{job_id}"


def active_job_key(item_template: str) -> str:
	return f"commera:variant_job_active:{item_template}"


def set_active_job(item_template: str, job_id: str, *, ttl: int = ACTIVE_KEY_TTL_SECONDS) -> None:
	frappe.cache.set_value(active_job_key(item_template), job_id, expires_in_sec=ttl)
