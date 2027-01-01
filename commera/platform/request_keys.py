import hashlib
import json

import frappe
from frappe import _

from commera.platform.db import latest_committed_reads

CLAIM_DOCTYPE = "Commera Booking Request"


def run_once_per_request_key(scope: str, request_key: str | None, payload, action):
	"""Commit the booking and its replay result in the same transaction."""
	if not request_key:
		return action()
	claim = lock_claim([frappe.session.user, scope, request_key], payload)
	if claim.fingerprint != get_digest(payload):
		frappe.throw(_("This request key was already used with different booking details."))
	if claim.result is not None:
		return claim.result

	result = action()
	save_claim_result(claim, result)
	return result


def lock_claim(key: list, payload=None) -> frappe._dict:
	"""One row per key. A second request waits here for the first to end, then reads what it saved."""
	name = get_digest(key)
	with latest_committed_reads():
		claim = frappe.qb.DocType(CLAIM_DOCTYPE)
		insert = (
			frappe.qb.into(claim).columns(claim.name, claim.fingerprint).insert(name, get_digest(payload))
		)
		if frappe.db.db_type == "mariadb":
			insert = insert.on_duplicate_key_update(claim.name, claim.name)
		else:
			insert = insert.on_conflict(claim.name).do_nothing()
		insert.run()
		stored = frappe.db.get_value(
			CLAIM_DOCTYPE, name, ["name", "fingerprint", "result"], as_dict=True, for_update=True
		)
	if stored.result is not None:
		stored.result = frappe.parse_json(stored.result)
	return stored


def save_claim_result(claim: frappe._dict, result):
	frappe.db.set_value(CLAIM_DOCTYPE, claim.name, "result", json.dumps(result))


def get_digest(value) -> str:
	return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
