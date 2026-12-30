# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Tests for the 10,000 variant cap, long-queue background variant jobs, retry recovery, and Socket.IO progress.

from unittest.mock import patch

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from rq.job import JobStatus

from commera.api.admin.catalog import (
	create_attribute,
	create_product,
	get_product,
	get_variant_job_status,
	retry_variant_job,
	save_product_options,
)
from commera.catalog.option_rules import DEFAULT_OPTION_ATTRIBUTE, SIZE_ATTRIBUTE
from commera.catalog.options import MAX_PRODUCT_VARIANTS, parse_options
from commera.catalog.variant_jobs import (
	ASYNC_VARIANT_THRESHOLD,
	VARIANT_REALTIME_EVENT,
	mark_job_queued,
	payload_key,
	release_variant_job,
	run_product_variants_job,
	status_key,
)
from commera.tests.test_admin_add_product import AddProductTestCase


def invoke_worker_from_enqueue(enqueue_mock, *, capture_events=None):
	_args, kwargs = enqueue_mock.call_args
	publish_patch = (
		patch(
			"frappe.publish_realtime",
			side_effect=lambda event, message, user=None, **kw: capture_events.append(
				(event, dict(message), user)
			),
		)
		if capture_events is not None
		else patch("frappe.publish_realtime")
	)
	with patch("frappe.db.commit"), publish_patch:
		return run_product_variants_job(
			variant_job_id=kwargs["variant_job_id"],
			item_template=kwargs["item_template"],
			configurator_name=kwargs["configurator_name"],
			attributes=kwargs["attributes"],
			wanted_rows=kwargs["wanted_rows"],
			switch_to_attribute=kwargs["switch_to_attribute"],
			total_to_create=kwargs["total_to_create"],
			price=kwargs["price"],
			sale_price=kwargs["sale_price"],
			mode=kwargs["mode"],
			notify_user=kwargs["notify_user"],
		)


class TestVariantJobs(AddProductTestCase):
	def setUp(self):
		super().setUp()
		self.color_attr = create_attribute(
			f"Palette {self.suffix}", ", ".join(f"Tone {i}" for i in range(1, 8))
		)["name"]
		self.size_attr = create_attribute(f"Measure {self.suffix}", ", ".join(f"M{i}" for i in range(1, 11)))[
			"name"
		]

	def cleanup_job(self, item_template: str, job_id: str) -> None:
		self.addCleanup(release_variant_job, item_template, job_id)
		self.addCleanup(frappe.cache.delete_value, status_key(job_id))
		self.addCleanup(frappe.cache.delete_value, payload_key(job_id))

	def test_variant_cap_allows_up_to_10000_and_refuses_above(self):
		self.assertEqual(MAX_PRODUCT_VARIANTS, 10_000)
		self.assertGreater(ASYNC_VARIANT_THRESHOLD, 0)

		options_at_limit = [
			{"attribute": self.color_attr, "values": [f"C{i}" for i in range(100)]},
			{"attribute": self.size_attr, "values": [f"S{i}" for i in range(100)]},
		]
		# Validate count check without mutating Item Attribute rows on 10,000 values.
		with patch("commera.catalog.options.add_missing_attribute_values", side_effect=lambda _a, v: v):
			parsed = parse_options(options_at_limit)
			self.assertEqual(len(parsed), 2)

		options_over_limit = [
			{"attribute": self.color_attr, "values": [f"C{i}" for i in range(101)]},
			{"attribute": self.size_attr, "values": [f"S{i}" for i in range(100)]},
		]
		with self.assertRaisesRegex(frappe.ValidationError, "10100 variants.*at most 10000"):
			parse_options(options_over_limit)

	def test_create_product_above_threshold_enqueues_on_long_queue_and_emits_realtime_progress(self):
		options = [
			{"attribute": self.color_attr, "values": [f"Tone {i}" for i in range(1, 7)]},
			{"attribute": self.size_attr, "values": [f"M{i}" for i in range(1, 11)]},
		]
		title = f"Async Tee {self.suffix}"

		with patch("frappe.enqueue") as enqueue_mock:
			response = create_product(
				title=title,
				category=self.item_group,
				options=options,
				price=1200,
				sale_price=999,
			)

		self.assertTrue(response["queued"])
		self.assertEqual(response["total"], 60)
		item_template = response["name"]
		job_id = response["job_id"]
		self.cleanup_job(item_template, job_id)

		enqueue_mock.assert_called_once()
		_args, kwargs = enqueue_mock.call_args
		self.assertEqual(kwargs["queue"], "long")
		self.assertTrue(kwargs["enqueue_after_commit"])
		self.assertEqual(kwargs["job_id"], job_id)

		queued_status = get_variant_job_status(job_id)
		self.assertEqual(queued_status["status"], "queued")
		self.assertEqual(queued_status["total"], 60)
		self.assertEqual(get_product(item_template)["active_variant_job"]["job_id"], job_id)

		events = []
		final = invoke_worker_from_enqueue(enqueue_mock, capture_events=events)

		self.assertEqual(final["status"], "done")
		self.assertEqual(final["percent"], 100)
		self.assertEqual(final["created"], 60)
		self.assertEqual(frappe.db.count("Item", {"variant_of": item_template}), 60)

		product = get_product(item_template)
		self.assertIsNone(product["active_variant_job"])
		self.assertEqual(len(product["variants"]), 6)
		self.assertEqual(sum(len(variant["sizes"]) for variant in product["variants"]), 60)
		self.assertEqual(
			{
				(size["default_rate"], size["sale_rate"])
				for variant in product["variants"]
				for size in variant["sizes"]
			},
			{(1200, 999)},
		)

		progress_events = [(msg, user) for event, msg, user in events if event == VARIANT_REALTIME_EVENT]
		self.assertTrue(progress_events)
		self.assertTrue(all(user == "Administrator" for _msg, user in progress_events))
		stages = [msg["stage"] for msg, _user in progress_events]
		self.assertIn("variants", stages)
		self.assertIn("pricing", stages)
		self.assertIn("pages", stages)
		self.assertEqual(stages[-1], "done")
		percents = [msg["percent"] for msg, _user in progress_events]
		self.assertEqual(percents, sorted(percents))
		self.assertEqual(percents[-1], 100)

	def test_concurrent_edits_block_before_commit_and_status_checks_permissions_and_stopped_worker(self):
		item_template = self.add_product(
			options=[
				{"attribute": self.color_attr, "values": ["Tone 1"]},
				{"attribute": self.size_attr, "values": ["M1", "M2"]},
			],
			price=750,
		)
		expanded = [
			{"attribute": self.color_attr, "values": [f"Tone {i}" for i in range(1, 8)]},
			{"attribute": self.size_attr, "values": [f"M{i}" for i in range(1, 10)]},
		]

		with patch("frappe.enqueue") as enqueue_mock:
			response = save_product_options(item_template, options=expanded)

		self.assertTrue(response["queued"])
		self.assertEqual(response["total"], 61)
		job_id = response["job_id"]
		self.cleanup_job(item_template, job_id)

		# Even before commit (RQ has no job yet), the atomic reservation must block a second request.
		with self.assertRaisesRegex(frappe.ValidationError, "still being created"):
			save_product_options(item_template, options=expanded)

		# Post-commit: unauthorized user is refused, while another Commera Admin can read status.
		mark_job_queued(item_template, job_id)
		outsider = create_user(f"no-access-{self.suffix.lower()}@example.com").name
		staff = create_user(f"staff-{self.suffix.lower()}@example.com", "Commera Admin").name
		self.addCleanup(frappe.set_user, "Administrator")

		frappe.set_user(outsider)
		with self.assertRaises(frappe.PermissionError):
			get_variant_job_status(job_id)

		frappe.set_user(staff)
		with patch("commera.catalog.variant_jobs.get_job_status", return_value=JobStatus.STARTED):
			staff_view = get_variant_job_status(job_id)
		self.assertEqual(staff_view["status"], "queued")

		frappe.set_user("Administrator")
		with patch("commera.catalog.variant_jobs.get_job_status", return_value=JobStatus.FAILED):
			failed = get_variant_job_status(job_id)
		self.assertEqual(failed["status"], "failed")
		self.assertTrue(failed["can_retry"])
		self.assertTrue(failed["error"])

		final = invoke_worker_from_enqueue(enqueue_mock)
		self.assertEqual(final["status"], "done")
		self.assertEqual(final["created"], 61)
		self.assertEqual(frappe.db.count("Item", {"variant_of": item_template}), 63)

	def test_switching_page_attribute_keeps_existing_variants_live_until_worker_completes(self):
		item_template = self.add_product(
			options=[{"attribute": SIZE_ATTRIBUTE, "values": ["S", "M"]}],
			price=850,
			sale_price=700,
		)
		old_codes = [
			size["item_code"]
			for variant in get_product(item_template)["variants"]
			for size in variant["sizes"]
		]
		self.assertEqual(len(old_codes), 2)

		switch_options = [
			{"attribute": self.color_attr, "values": [f"Tone {i}" for i in range(1, 7)]},
			{"attribute": self.size_attr, "values": [f"M{i}" for i in range(1, 11)]},
		]
		with patch("frappe.enqueue") as enqueue_mock:
			response = save_product_options(item_template, options=switch_options)

		self.assertTrue(response["queued"])
		self.cleanup_job(item_template, response["job_id"])

		# Before the worker runs, the old configurator and variants must remain active and sellable.
		before_worker = get_product(item_template)
		self.assertEqual(before_worker["option_attribute"], DEFAULT_OPTION_ATTRIBUTE)
		self.assertEqual(
			[frappe.db.get_value("Item", code, "disabled") for code in old_codes],
			[0, 0],
		)

		final = invoke_worker_from_enqueue(enqueue_mock)
		self.assertEqual(final["status"], "done")
		self.assertEqual(final["created"], 60)
		self.assertEqual(final["disabled"], 2)

		after_worker = get_product(item_template)
		self.assertEqual(after_worker["option_attribute"], self.color_attr)
		self.assertEqual(
			[frappe.db.get_value("Item", code, "disabled") for code in old_codes],
			[1, 1],
		)
		self.assertEqual(
			{
				(size["default_rate"], size["sale_rate"])
				for variant in after_worker["variants"]
				for size in variant["sizes"]
			},
			{(850, 700)},
		)

	def test_retry_after_partial_item_creation_failure_finishes_and_prices_all_variants(self):
		item_template = self.add_product(
			options=[
				{"attribute": self.color_attr, "values": ["Tone 1"]},
				{"attribute": self.size_attr, "values": ["M1", "M2"]},
			],
			price=950,
			sale_price=800,
		)
		expanded = [
			{"attribute": self.color_attr, "values": [f"Tone {i}" for i in range(1, 8)]},
			{"attribute": self.size_attr, "values": [f"M{i}" for i in range(1, 10)]},
		]

		with patch("frappe.enqueue") as first_enqueue:
			first_response = save_product_options(item_template, options=expanded)
		first_job_id = first_response["job_id"]
		self.cleanup_job(item_template, first_job_id)

		# Simulate a crash right after all 61 new Items were created, before pricing ran.
		with (
			patch("frappe.db.rollback"),
			patch("commera.catalog.options.price_new_variants", side_effect=RuntimeError("db_internal_boom")),
		):
			failed = invoke_worker_from_enqueue(first_enqueue)

		self.assertEqual(failed["status"], "failed")
		self.assertTrue(failed["can_retry"])
		self.assertNotIn("db_internal_boom", failed["error"])
		self.assertEqual(get_product(item_template)["active_variant_job"]["job_id"], first_job_id)

		# All 61 items exist in Item, none are listed on pages yet, and none are priced yet.
		self.assertEqual(frappe.db.count("Item", {"variant_of": item_template}), 63)

		# Retry via the recovery endpoint: must price all 61 previously created items and sync pages.
		with patch("frappe.enqueue") as retry_enqueue:
			retry_response = retry_variant_job(first_job_id)
		retry_job_id = retry_response["job_id"]
		self.cleanup_job(item_template, retry_job_id)
		self.assertTrue(retry_response["queued"])
		self.assertEqual(retry_response["total"], 0)

		final = invoke_worker_from_enqueue(retry_enqueue)
		self.assertEqual(final["status"], "done")
		self.assertEqual(final["created"], 0)

		product = get_product(item_template)
		self.assertIsNone(product["active_variant_job"])
		all_sizes = [size for variant in product["variants"] for size in variant["sizes"]]
		self.assertEqual(len(all_sizes), 63)
		self.assertEqual(
			{(size["default_rate"], size["sale_rate"]) for size in all_sizes},
			{(950, 800)},
		)

	def test_sync_edit_holds_lock_until_commit_and_empty_removal_fails_before_enqueue(self):
		item_template = self.add_product(
			options=[
				{"attribute": self.color_attr, "values": ["Tone 1"]},
				{"attribute": self.size_attr, "values": ["M1", "M2"]},
			],
			price=600,
		)
		save_product_options(
			item_template,
			options=[
				{"attribute": self.color_attr, "values": ["Tone 1"]},
				{"attribute": self.size_attr, "values": ["M1", "M2", "M3"]},
			],
		)
		# Simulate a separate HTTP request (fresh frappe.local) arriving before commit.
		saved_locks = frappe.local._commera_sync_variant_locks
		frappe.local._commera_sync_variant_locks = {}
		try:
			with self.assertRaisesRegex(frappe.ValidationError, "still being created"):
				save_product_options(
					item_template,
					options=[
						{"attribute": self.color_attr, "values": ["Tone 1"]},
						{"attribute": self.size_attr, "values": ["M1", "M2", "M3", "M4"]},
					],
				)
		finally:
			frappe.local._commera_sync_variant_locks = saved_locks

		# A failed sync edit that already mutated DB rows must keep its lock until rollback.
		crash_template = self.add_product(
			options=[
				{"attribute": self.color_attr, "values": ["Tone 1"]},
				{"attribute": self.size_attr, "values": ["M1", "M2"]},
			],
			price=600,
		)
		with (
			patch("commera.catalog.options.sync_variant_options", side_effect=RuntimeError("sync_page_boom")),
			self.assertRaisesRegex(RuntimeError, "sync_page_boom"),
		):
			save_product_options(
				crash_template,
				options=[
					{"attribute": self.color_attr, "values": ["Tone 1"]},
					{"attribute": self.size_attr, "values": ["M1", "M3"]},
				],
			)
		with self.assertRaisesRegex(frappe.ValidationError, "still being created"):
			save_product_options(
				crash_template,
				options=[
					{"attribute": self.color_attr, "values": ["Tone 1"]},
					{"attribute": self.size_attr, "values": ["M1", "M4"]},
				],
			)

		# Build a 54-variant product (Size attribute) and attempt to remove all 54 pairs via `remove`.
		with patch("frappe.enqueue") as seed_enqueue:
			big_resp = create_product(
				title=f"Empty Removal {self.suffix}",
				category=self.item_group,
				options=[
					{"attribute": self.color_attr, "values": [f"Tone {i}" for i in range(1, 7)]},
					{"attribute": SIZE_ATTRIBUTE, "values": [f"S{i}" for i in range(1, 10)]},
				],
				price=600,
			)
		big_template = big_resp["name"]
		self.cleanup_job(big_template, big_resp["job_id"])
		invoke_worker_from_enqueue(seed_enqueue)

		all_pairs = [
			{"option": variant["option"], "size": size["size"]}
			for variant in get_product(big_template)["variants"]
			for size in variant["sizes"]
		]
		self.assertEqual(len(all_pairs), 54)
		with (
			patch("frappe.enqueue") as enqueue_mock,
			self.assertRaisesRegex(frappe.ValidationError, "Keep at least one variant"),
		):
			save_product_options(big_template, remove=all_pairs)
		enqueue_mock.assert_not_called()

	def test_stale_retry_is_refused_after_newer_edit_and_removal_retry_disables_all_removed_items(self):
		item_template = self.add_product(
			options=[
				{"attribute": self.color_attr, "values": ["Tone 1"]},
				{"attribute": self.size_attr, "values": ["M1", "M2"]},
			],
			price=700,
		)
		expanded = [
			{"attribute": self.color_attr, "values": [f"Tone {i}" for i in range(1, 7)]},
			{"attribute": self.size_attr, "values": [f"M{i}" for i in range(1, 10)]},
		]
		with patch("frappe.enqueue") as first_enqueue:
			first_response = save_product_options(item_template, options=expanded)
		stale_job_id = first_response["job_id"]
		self.cleanup_job(item_template, stale_job_id)

		with (
			patch("frappe.db.rollback"),
			patch("commera.catalog.options.price_new_variants", side_effect=RuntimeError("boom")),
		):
			invoke_worker_from_enqueue(first_enqueue)
		self.assertEqual(get_product(item_template)["active_variant_job"]["job_id"], stale_job_id)

		# A refused edit must leave the failed Retry banner intact and retryable.
		with self.assertRaises(frappe.ValidationError):
			save_product_options(item_template, add=[], remove=[])
		self.assertEqual(get_product(item_template)["active_variant_job"]["job_id"], stale_job_id)
		self.assertTrue(get_variant_job_status(stale_job_id)["can_retry"])

		# A newer successful synchronous edit supersedes the stale failed job in status and CAS.
		save_product_options(
			item_template,
			options=[
				{"attribute": self.color_attr, "values": ["Tone 1"]},
				{"attribute": self.size_attr, "values": ["M1", "M2", "M3"]},
			],
		)
		self.assertFalse(get_variant_job_status(stale_job_id)["can_retry"])
		with self.assertRaisesRegex(frappe.ValidationError, "no longer current"):
			retry_variant_job(stale_job_id)

		# Test removing 53 of 54 variants with a partial page-sync crash and retry.
		with patch("frappe.enqueue") as grow_enqueue:
			grow_resp = save_product_options(item_template, options=expanded)
		self.assertTrue(grow_resp["queued"])
		self.cleanup_job(item_template, grow_resp["job_id"])
		invoke_worker_from_enqueue(grow_enqueue)
		self.assertEqual(frappe.db.count("Item", {"variant_of": item_template, "disabled": 0}), 54)

		shrunk = [
			{"attribute": self.color_attr, "values": ["Tone 1"]},
			{"attribute": self.size_attr, "values": ["M1"]},
		]
		with patch("frappe.enqueue") as shrink_enqueue:
			shrink_resp = save_product_options(item_template, options=shrunk)
		self.assertTrue(shrink_resp["queued"])
		shrink_job_id = shrink_resp["job_id"]
		self.cleanup_job(item_template, shrink_job_id)

		from commera.catalog.variants import save_variant_rows as real_save_variant_rows

		calls = {"count": 0}

		def crash_mid_pages(*args, **kwargs):
			calls["count"] += 1
			if calls["count"] == 3:
				raise RuntimeError("page_crash")
			return real_save_variant_rows(*args, **kwargs)

		with (
			patch("frappe.db.rollback"),
			patch("commera.catalog.variants.save_variant_rows", side_effect=crash_mid_pages),
		):
			invoke_worker_from_enqueue(shrink_enqueue)
		self.assertEqual(calls["count"], 3)

		with patch("frappe.enqueue") as retry_shrink_enqueue:
			retry_shrink = retry_variant_job(shrink_job_id)
		self.cleanup_job(item_template, retry_shrink["job_id"])
		invoke_worker_from_enqueue(retry_shrink_enqueue)

		self.assertEqual(frappe.db.count("Item", {"variant_of": item_template, "disabled": 0}), 1)
		listed_pages = [variant for variant in get_product(item_template)["variants"] if variant["sizes"]]
		self.assertEqual(len(listed_pages), 1)
		self.assertEqual(len(listed_pages[0]["sizes"]), 1)
