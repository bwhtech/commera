import hashlib
import json

import frappe
from frappe import _

from commera.platform.db import latest_committed_reads


def run_once_per_request_key(scope: str, request_key: str | None, payload, action):
	"""Commit the booking and its replay result in the same transaction."""
	if not request_key:
		return action()
	name = hashlib.sha256(json.dumps([frappe.session.user, scope, request_key]).encode()).hexdigest()
	fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
	doctype = "Commera Booking Request"
	with latest_committed_reads():
		claim = frappe.qb.DocType(doctype)
		insert = frappe.qb.into(claim).columns(claim.name, claim.fingerprint).insert(name, fingerprint)
		if frappe.db.db_type == "mariadb":
			insert = insert.on_duplicate_key_update(claim.name, claim.name)
		else:
			insert = insert.on_conflict(claim.name).do_nothing()
		insert.run()
		stored = frappe.db.get_value(doctype, name, ["fingerprint", "result"], as_dict=True, for_update=True)
	if stored.fingerprint != fingerprint:
		frappe.throw(_("This request key was already used with different booking details."))
	if stored.result is not None:
		return frappe.parse_json(stored.result)

	result = action()
	frappe.db.set_value(doctype, name, "result", json.dumps(result))
	return result
