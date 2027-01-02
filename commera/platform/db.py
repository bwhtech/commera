import random
import time
from contextlib import contextmanager
from functools import partial, wraps

import frappe
from frappe import _
from frappe.utils import create_batch

from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE

DEADLOCK_ATTEMPTS = 3


def get_rows(doctype: str, fieldname: str, values: list, fields: list, filters: dict | None = None) -> dict:
	"""Rows whose `fieldname` is one of `values`, grouped by that value, in IN (...) sized batches."""
	grouped = {}
	for chunk in create_batch(list(dict.fromkeys(values)), IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			doctype,
			filters={**(filters or {}), fieldname: ["in", chunk]},
			fields=list(dict.fromkeys([fieldname, *fields])),
			order_by="idx asc" if frappe.get_meta(doctype).istable else "creation asc",
		):
			grouped.setdefault(row[fieldname], []).append(row)
	return grouped


@contextmanager
def latest_committed_reads():
	# MariaDB 11.6+ turns innodb_snapshot_isolation on: a locking read or update of a row another request
	# committed after this transaction began fails with 1020 instead of returning the latest version.
	setting = (
		frappe.db.sql("SHOW SESSION VARIABLES LIKE 'innodb_snapshot_isolation'")
		if frappe.db.db_type == "mariadb"
		else ()
	)
	if not setting or setting[0][1] != "ON":
		yield
		return
	frappe.db.sql("SET SESSION innodb_snapshot_isolation = OFF")
	try:
		yield
	finally:
		frappe.db.sql("SET SESSION innodb_snapshot_isolation = ON")


# Rolls back the whole transaction, so wrap a request's entire unit of work, never a step inside one.
def retry_on_deadlock(function):
	@wraps(function)
	def wrapper(*args, **kwargs):
		for attempt in range(1, DEADLOCK_ATTEMPTS + 1):
			try:
				return function(*args, **kwargs)
			except frappe.QueryDeadlockError:
				if attempt == DEADLOCK_ATTEMPTS:
					raise
				frappe.db.rollback()
				time.sleep(random.uniform(0.05, 0.2) * attempt)

	return wrapper


def retry_until_commit(function):
	@wraps(function)
	def wrapper(*args, **kwargs):
		for attempt in range(1, DEADLOCK_ATTEMPTS + 1):
			commits = []
			frappe.db.after_commit.add(partial(commits.append, True))
			try:
				return function(*args, **kwargs)
			except (frappe.QueryDeadlockError, frappe.QueryTimeoutError) as error:
				if commits:
					raise
				frappe.db.rollback()
				if attempt == DEADLOCK_ATTEMPTS or isinstance(error, frappe.QueryTimeoutError):
					frappe.throw(_("Another change is still being saved. Wait a moment, then try again."))
				time.sleep(random.uniform(0.05, 0.2) * attempt)

	return wrapper
