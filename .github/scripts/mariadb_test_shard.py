"""Run queued Commera test modules in one long-lived process on one MariaDB site."""

import argparse
import fcntl
import json
import os
import sys
import time
import traceback
import unittest
from pathlib import Path


def take_index(queue_path: Path, total: int) -> int | None:
	with open(queue_path, "r+") as fh:  # nosemgrep: frappe-security-file-traversal
		fcntl.flock(fh, fcntl.LOCK_EX)
		try:
			idx = int((fh.read() or "0").strip())
			if idx >= total:
				return None
			fh.seek(0)
			fh.truncate()
			fh.write(f"{idx + 1}\n")
			fh.flush()
			return idx
		finally:
			fcntl.flock(fh, fcntl.LOCK_UN)


def enable_fast_passwords() -> None:
	try:
		from frappe.tests.utils import set_test_password_rounds

		set_test_password_rounds(True)
		return
	except ImportError:
		pass
	try:
		from frappe.utils import password as pwd_mod

		if hasattr(pwd_mod, "passlibctx"):
			pwd_mod.passlibctx.update(pbkdf2_sha256__rounds=1000)
	except Exception:
		pass


def _noop(*_args, **_kwargs) -> None:
	return None


def install_test_accelerators():
	"""Keep immutable DocType Meta across bare clear_cache() and skip Desk-only save side effects."""
	import frappe
	from frappe.model import document as doc_mod
	from frappe.model import meta as meta_mod

	frappe.local.conf["disable_global_search"] = True
	for attr in ("notify_update", "reset_seen"):
		setattr(doc_mod.Document, attr, _noop)

	orig_save_version = doc_mod.Document.save_version

	def save_version_when_asked(self):
		# A test of a record's history turns in_test off, as Frappe itself needs, to get real versions.
		if not frappe.in_test:
			orig_save_version(self)

	doc_mod.Document.save_version = save_version_when_asked

	local_metas: dict[str, object] = {}
	orig_get_meta = meta_mod.get_meta
	orig_clear_meta_cache = meta_mod.clear_meta_cache

	def fast_get_meta(doctype, cached: bool = True):
		if cached and isinstance(doctype, str):
			hit = local_metas.get(doctype)
			if hit is not None:
				return hit
			obj = orig_get_meta(doctype, cached=True)
			local_metas[doctype] = obj
			return obj
		return orig_get_meta(doctype, cached=cached)

	def fast_clear_meta_cache(doctype: str = "*"):
		if doctype != "*":
			local_metas.pop(doctype, None)
		return orig_clear_meta_cache(doctype)

	meta_mod.get_meta = fast_get_meta
	meta_mod.clear_meta_cache = fast_clear_meta_cache
	frappe.get_meta = fast_get_meta
	return local_metas.clear


def format_duration(seconds: float) -> str:
	if seconds >= 60:
		mins, rem = divmod(seconds, 60)
		return f"{int(mins)}m{rem:04.1f}s"
	return f"{seconds:.1f}s"


def main(options: argparse.Namespace) -> int:
	import frappe
	from frappe.testing import TestConfig, TestRunner, discover_module_tests
	from frappe.testing.environment import _cleanup_after_tests, _initialize_test_environment
	from frappe.tests.utils.generators import _clear_test_log

	wall_start = time.monotonic()
	cpu_start = os.times()
	env_initialized = False
	passed = True
	total_run = 0
	total_failures = 0
	total_errors = 0
	total_skipped = 0
	module_timings: list[tuple[float, str]] = []
	setup_dt = 0.0

	try:
		frappe.init(options.site)
		_clear_test_log()
		enable_fast_passwords()
		test_config = TestConfig()
		_initialize_test_environment(options.site, test_config)
		reset_meta_cache = install_test_accelerators()
		env_initialized = True

		runner = TestRunner(verbosity=1, tb_locals=False, cfg=test_config)
		prepared_categories: set[tuple[str, str]] = set()
		original_prepare = runner._prepare_category

		def prepare_once(category, suite, app):
			key = (app, category.lower())
			if key in prepared_categories:
				return
			prepared_categories.add(key)
			original_prepare(category, suite, app)

		runner._prepare_category = prepare_once
		text_runner = unittest.TextTestRunner(stream=sys.stdout, verbosity=1)

		modules: list[str] = json.loads(options.modules.read_text())
		total = len(modules)
		setup_dt = time.monotonic() - wall_start

		while (idx := take_index(options.queue, total)) is not None:
			module = modules[idx]
			t0 = time.monotonic()
			ok = True
			try:
				runner.per_app_categories.clear()
				discover_module_tests([module], runner, options.app)
				for _app, _category, suite in runner.iterRun():
					res = text_runner.run(suite)
					total_run += res.testsRun
					total_failures += len(res.failures)
					total_errors += len(res.errors)
					total_skipped += len(res.skipped)
					if not res.wasSuccessful():
						ok = False
						print(f"::error::Shard {options.shard} FAILED in {module}", flush=True)
			except Exception:
				traceback.print_exc()
				ok = False
				total_errors += 1
				print(f"::error::Shard {options.shard} EXCEPTION in {module}", flush=True)
			finally:
				reset_meta_cache()
				if getattr(frappe.local, "request", None) is not None:
					frappe.local.request = None
				if getattr(frappe.local, "db", None) is not None:
					frappe.db.rollback()
				dt = time.monotonic() - t0
				module_timings.append((dt, module))
				passed = passed and ok
	finally:
		if env_initialized:
			try:
				_cleanup_after_tests()
			except Exception:
				traceback.print_exc()

	wall_total = time.monotonic() - wall_start
	cpu_end = os.times()
	cpu_user = cpu_end.user - cpu_start.user
	cpu_sys = cpu_end.system - cpu_start.system
	module_timings.sort(reverse=True)
	top5 = ", ".join(f"{m.rsplit('.', 1)[-1]}={dt:.1f}s" for dt, m in module_timings[:5])
	print(
		f"[worker-summary] shard={options.shard} site={options.site} modules={len(module_timings)} "
		f"tests={total_run} failures={total_failures} errors={total_errors} skipped={total_skipped} "
		f"wall={format_duration(wall_total)} setup={format_duration(setup_dt)} "
		f"cpu={cpu_user:.1f}u+{cpu_sys:.1f}s top5=[{top5}]",
		flush=True,
	)
	return 0 if passed else 1


if __name__ == "__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("shard", type=int)
	parser.add_argument("site")
	parser.add_argument("--app", default="commera")
	parser.add_argument("--modules", type=Path, required=True)
	parser.add_argument("--queue", type=Path, required=True)
	code = main(parser.parse_args())
	sys.stdout.flush()
	sys.stderr.flush()
	os._exit(code)
