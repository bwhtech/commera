import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils.data import cint, cstr, flt

from commera.analytics import ai_referrers, events
from commera.platform.roles import has_app_permission

CLIENT_EVENTS = ("page_view", "view_item", "add_to_cart", "begin_checkout")
UTM_KEYS = ("source", "medium", "campaign", "term", "content")


def get_capture_payload():
	payload = frappe.request.get_json(silent=True) if frappe.request else None
	if not isinstance(payload, dict):
		payload = frappe.form_dict
	return payload


# nosemgrep: security.guest-whitelisted-method  # anonymous beacon: validated, clamped, rate-limited
@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=600, seconds=60)
def capture():
	if not events.is_first_party_enabled():
		return
	if has_app_permission():
		return
	payload = get_capture_payload()
	# purchase is deliberately excluded — the server logs it at order submit
	if payload.get("event") not in CLIENT_EVENTS:
		frappe.throw(frappe._("Unknown analytics event"))

	item_code = cstr(payload.get("item_code") or "")
	if item_code and not frappe.db.exists("Item", item_code):
		item_code = None
	# The storefront script tags AI visits too; this covers clients that do not run it.
	utm = ai_referrers.tag_ai_visit(
		{key: events.clip(payload.get(f"utm_{key}"), 140) for key in UTM_KEYS}, payload.get("referrer")
	)

	# Direct parameterized INSERT avoids full ORM Document/meta overhead on high-frequency guest beacons.
	now = frappe.utils.now()
	owner = frappe.session.user or "Guest"
	frappe.db.sql(
		"""
		INSERT INTO `tabStorefront Analytics Event` (
			name, creation, modified, modified_by, owner, docstatus, idx,
			event, session_id, visitor_user, device, item_code, qty, value,
			currency, path, referrer, utm_source, utm_medium, utm_campaign,
			utm_term, utm_content, items_json
		) VALUES (
			%s, %s, %s, %s, %s, 0, 0,
			%s, %s, %s, %s, %s, %s, %s,
			%s, %s, %s, %s, %s, %s,
			%s, %s, %s
		)
		""",
		(
			frappe.generate_hash(length=10),
			now,
			now,
			owner,
			owner,
			payload.get("event"),
			events.clip(payload.get("session_id"), 64),
			events.get_visitor_user(),
			events.get_device(events.get_user_agent()),
			item_code or None,
			cint(payload.get("qty")),
			flt(payload.get("value")),
			events.clip(payload.get("currency"), 8),
			events.clip(payload.get("path"), 255),
			events.clip(payload.get("referrer"), 255),
			utm["source"],
			utm["medium"],
			utm["campaign"],
			utm["term"],
			utm["content"],
			events.get_items_snapshot(payload.get("items")),
		),
	)
