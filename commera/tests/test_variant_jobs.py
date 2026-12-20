# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Tests for the 10,000 variant cap, long-queue background variant jobs, and realtime Socket.IO progress.

from unittest.mock import patch

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from rq.job import JobStatus

from commera.api.admin.catalog import (
	create_attribute,
	create_product,
	get_product,
	get_variant_job_status,
	save_product_options,
)
from commera.catalog.options import MAX_PRODUCT_VARIANTS, parse_options
from commera.catalog.variant_jobs import (
	ASYNC_VARIANT_THRESHOLD,
	VARIANT_REALTIME_EVENT,
	clear_active_job,
	run_product_variants_job,
	status_key,
)
from commera.tests.test_admin_add_product import AddProductTestCase


class TestVariantJobs(AddProductTestCase):
	def setUp(self):
		super().setUp()
		self.color_attr = create_attribute(
			f"Palette {self.suffix}", ", ".join(f"Tone {i}" for i in range(1, 8))
		)["name"]
		self.size_attr = create_attribute(f"Measure {self.suffix}", ", ".join(f"M{i}" for i in range(1, 11)))[
			"name"
		]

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
		self.addCleanup(clear_active_job, item_template, job_id)
		self.addCleanup(frappe.cache.delete_value, status_key(job_id))

		enqueue_mock.assert_called_once()
		_args, kwargs = enqueue_mock.call_args
		self.assertEqual(kwargs["queue"], "long")
		self.assertTrue(kwargs["enqueue_after_commit"])
		self.assertEqual(kwargs["job_id"], job_id)

		with patch("commera.catalog.variant_jobs.get_job_status", return_value=JobStatus.QUEUED):
			queued_status = get_variant_job_status(job_id)
			self.assertEqual(queued_status["status"], "queued")
			self.assertEqual(queued_status["total"], 60)
			self.assertEqual(get_product(item_template)["active_variant_job"]["job_id"], job_id)

		events = []
		with (
			patch("frappe.db.commit"),
			patch(
				"frappe.publish_realtime",
				side_effect=lambda event, message, user=None, **kw: events.append(
					(event, dict(message), user)
				),
			),
		):
			final = run_product_variants_job(
				variant_job_id=kwargs["variant_job_id"],
				item_template=kwargs["item_template"],
				configurator_name=kwargs["configurator_name"],
				attributes=kwargs["attributes"],
				wanted_rows=kwargs["wanted_rows"],
				replaced_codes=kwargs["replaced_codes"],
				total_to_create=kwargs["total_to_create"],
				price=kwargs["price"],
				sale_price=kwargs["sale_price"],
				mode=kwargs["mode"],
				notify_user=kwargs["notify_user"],
			)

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
		self.assertIn("pages", stages)
		self.assertIn("pricing", stages)
		self.assertEqual(stages[-1], "done")
		percents = [msg["percent"] for msg, _user in progress_events]
		self.assertEqual(percents, sorted(percents))
		self.assertEqual(percents[-1], 100)

	def test_save_product_options_above_threshold_enqueues_and_blocks_concurrent_edits(self):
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
		self.addCleanup(clear_active_job, item_template, job_id)
		self.addCleanup(frappe.cache.delete_value, status_key(job_id))

		with patch("commera.catalog.variant_jobs.get_job_status", return_value=JobStatus.STARTED):
			with self.assertRaisesRegex(frappe.ValidationError, "still being created"):
				save_product_options(item_template, options=expanded)

		_args, kwargs = enqueue_mock.call_args
		self.assertEqual(kwargs["queue"], "long")
		with patch("frappe.db.commit"), patch("frappe.publish_realtime"):
			final = run_product_variants_job(
				variant_job_id=kwargs["variant_job_id"],
				item_template=kwargs["item_template"],
				configurator_name=kwargs["configurator_name"],
				attributes=kwargs["attributes"],
				wanted_rows=kwargs["wanted_rows"],
				replaced_codes=kwargs["replaced_codes"],
				total_to_create=kwargs["total_to_create"],
				price=kwargs["price"],
				sale_price=kwargs["sale_price"],
				mode=kwargs["mode"],
				notify_user=kwargs["notify_user"],
			)

		self.assertEqual(final["status"], "done")
		self.assertEqual(final["created"], 61)
		self.assertEqual(frappe.db.count("Item", {"variant_of": item_template}), 63)

	def test_variant_job_status_detects_stopped_worker_and_enforces_permissions(self):
		options = [
			{"attribute": self.color_attr, "values": [f"Tone {i}" for i in range(1, 7)]},
			{"attribute": self.size_attr, "values": [f"M{i}" for i in range(1, 11)]},
		]
		with patch("frappe.enqueue"):
			response = create_product(
				title=f"Dead Job {self.suffix}", category=self.item_group, options=options
			)

		job_id = response["job_id"]
		item_template = response["name"]
		self.addCleanup(clear_active_job, item_template, job_id)
		self.addCleanup(frappe.cache.delete_value, status_key(job_id))

		guest_email = f"no-access-{self.suffix.lower()}@example.com"
		create_user(guest_email)
		frappe.set_user(guest_email)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			get_variant_job_status(job_id)

		frappe.set_user("Administrator")
		with patch("commera.catalog.variant_jobs.get_job_status", return_value=JobStatus.FAILED):
			failed = get_variant_job_status(job_id)
		self.assertEqual(failed["status"], "failed")
		self.assertTrue(failed["error"])
