import frappe
from frappe.query_builder import DocType
from frappe.query_builder.functions import Lower
from frappe.utils import (
	add_days,
	add_to_date,
	cint,
	create_batch,
	cstr,
	flt,
	get_datetime,
	now_datetime,
	validate_email_address,
)

from commera.checkout.guest import get_guest_cart_key, is_guest
from commera.commera.doctype.commera_cart.commera_cart import get_session_cart
from commera.localization import get_localization
from commera.sdk import STORE_ORDER_TYPE

ABANDONED_CHECKOUT_DOCTYPE = "Commera Abandoned Checkout"
ABANDONMENT_IDLE_MINUTES = 10
EXPIRY_DAYS = 30
RETENTION_DAYS = 90
SWEEP_BATCH_LIMIT = 200
OPEN_STATUSES = ("In Progress", "Abandoned")


def record_checkout_activity(
	*,
	email: str | None,
	cart=None,
	quotation=None,
	user: str | None = None,
	cart_key: str | None = None,
	customer_name: str | None = None,
	language: str | None = None,
	market: str | None = None,
) -> str | None:
	"""Create or refresh the open abandoned checkout snapshot for this shopper session."""
	normalized_email = normalize_email(email)
	if not normalized_email:
		return None

	session_user = resolve_session_user(user, cart_key)
	session_cart_key = cart_key or (get_guest_cart_key() if not session_user else None)
	session_cart = cart or get_session_cart(for_update=False)
	snapshot = build_checkout_snapshot(session_cart, quotation)
	if not snapshot or not snapshot["lines"]:
		return None

	existing_name = find_open_checkout_name(
		email=normalized_email,
		user=session_user,
		cart_key=session_cart_key,
		cart_name=session_cart.name if session_cart else None,
		quotation_name=quotation.name if quotation else None,
	)
	if existing_name:
		checkout = frappe.get_doc(ABANDONED_CHECKOUT_DOCTYPE, existing_name, for_update=True)
		reset_abandoned_wait_if_needed(checkout)
	else:
		checkout = frappe.new_doc(ABANDONED_CHECKOUT_DOCTYPE)
		checkout.status = "In Progress"

	checkout.update(
		{
			"email": normalized_email,
			"customer_name": resolve_customer_name(customer_name, quotation, session_user, checkout),
			"user": session_user or checkout.user,
			# An account takes over the record it finds, so the guest who started it must not reach it again.
			"cart_key": session_cart_key or (None if session_user else checkout.cart_key),
			"cart": session_cart.name if session_cart else checkout.cart,
			"quotation": quotation.name if quotation else checkout.quotation,
			"market": market or snapshot["market"] or get_localization().market.handle,
			"language": language or getattr(quotation, "language", None) or frappe.local.lang or "en",
			"currency": snapshot["currency"],
			"grand_total": snapshot["grand_total"],
			"discount_codes": snapshot["discount_codes"],
			"last_activity_at": now_datetime(),
		}
	)
	checkout.set("lines", snapshot["lines"])
	# Guest/shopper checkout writes to an internal tracking record they do not hold DocType write perms on.
	checkout.save(ignore_permissions=True)
	return checkout.name


def sweep_abandoned_checkouts():
	"""Mark idle In Progress checkouts as Abandoned and emit the automation trigger event."""
	cutoff = add_to_date(now_datetime(), minutes=-ABANDONMENT_IDLE_MINUTES)
	names = frappe.get_all(
		ABANDONED_CHECKOUT_DOCTYPE,
		filters={"status": "In Progress", "last_activity_at": ("<=", cutoff)},
		pluck="name",
		order_by="last_activity_at asc",
		limit=SWEEP_BATCH_LIMIT,
	)
	for name in names:
		transition_checkout_to_abandoned(name, cutoff)


def transition_checkout_to_abandoned(name: str, cutoff=None):
	cutoff = cutoff or add_to_date(now_datetime(), minutes=-ABANDONMENT_IDLE_MINUTES)
	checkout = frappe.get_doc(ABANDONED_CHECKOUT_DOCTYPE, name, for_update=True)
	if checkout.status != "In Progress" or get_datetime(checkout.last_activity_at) > get_datetime(cutoff):
		return False

	if recent_order := find_recent_order_for_checkout(checkout):
		set_checkout_recovered(checkout, recent_order)
		return False

	if is_linked_cart_emptied(checkout):
		checkout.status = "Expired"
		checkout.save(ignore_permissions=True)
		return False

	checkout.status = "Abandoned"
	checkout.abandoned_at = now_datetime()
	# Background scheduler sweep updating internal checkout tracking state.
	checkout.save(ignore_permissions=True)
	emit_abandoned_event(checkout)
	return True


def mark_checkout_recovered(sales_order, quotation=None, shopper: str | None = None):
	"""Close any open abandoned checkouts for this order and wake waiting automation flows."""
	try:
		names = find_matching_open_checkouts(sales_order, quotation, shopper)
		for name in names:
			recover_single_checkout(name, sales_order.name)
	except Exception:
		frappe.log_error(
			title="Abandoned checkout recovery sync failed",
			reference_doctype="Sales Order",
			reference_name=sales_order.name,
		)


def recover_single_checkout(name: str, sales_order_name: str):
	checkout = frappe.get_doc(ABANDONED_CHECKOUT_DOCTYPE, name, for_update=True)
	if checkout.status not in OPEN_STATUSES:
		return
	set_checkout_recovered(checkout, sales_order_name)
	emit_order_placed_event(checkout, sales_order_name)


def set_checkout_recovered(checkout, sales_order_name: str):
	checkout.status = "Recovered"
	checkout.recovered_order = sales_order_name
	checkout.recovered_at = now_datetime()
	checkout.recovered_via_email = (
		1 if cint(checkout.recovery_clicks) > 0 or checkout.recovery_email_status == "Sent" else 0
	)
	# Order placement closes the shopper's internal abandoned checkout record.
	checkout.save(ignore_permissions=True)


def cancel_pending_waits(checkout_name: str):
	"""Cancel waiting automation runs and event subscriptions when a shopper resumes checkout."""
	if not frappe.db.exists("DocType", "Automation Trigger Queue"):
		return
	queue = DocType("Automation Trigger Queue")
	queue_rows = (
		frappe.qb.from_(queue)
		.select(queue.name)
		.where(
			(queue.ref_doctype == ABANDONED_CHECKOUT_DOCTYPE)
			& (queue.ref_name == checkout_name)
			& queue.status.isin(["Pending", "Scheduled"])
		)
		.run(pluck=True)
	)
	if queue_rows:
		frappe.qb.update(queue).set(queue.status, "Skipped").where(queue.name.isin(queue_rows)).run()
	if frappe.db.exists("DocType", "Automation Event Subscription"):
		subscription = DocType("Automation Event Subscription")
		condition = (subscription.correlation_key == checkout_name) & (subscription.status == "Waiting")
		if queue_rows:
			condition = condition | (
				subscription.resume_queue.isin(queue_rows) & (subscription.status == "Waiting")
			)
		frappe.qb.update(subscription).set(subscription.status, "Cancelled").where(condition).run()


def cleanup_old_abandoned_checkouts():
	"""Expire 30-day abandoned checkouts and purge 90-day terminal records."""
	now = now_datetime()
	expiry_cutoff = add_days(now, -EXPIRY_DAYS)
	expired_names = frappe.get_all(
		ABANDONED_CHECKOUT_DOCTYPE,
		filters={"status": "Abandoned", "abandoned_at": ("<", expiry_cutoff)},
		pluck="name",
	)
	for batch in create_batch(expired_names, 500):
		for checkout_name in batch:
			cancel_pending_waits(checkout_name)
		table = DocType(ABANDONED_CHECKOUT_DOCTYPE)
		frappe.qb.update(table).set(table.status, "Expired").where(table.name.isin(batch)).run()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # daily retention batch

	retention_cutoff = add_days(now, -RETENTION_DAYS)
	purge_names = frappe.get_all(
		ABANDONED_CHECKOUT_DOCTYPE,
		filters={"status": ("in", ("Expired", "In Progress")), "modified": ("<", retention_cutoff)},
		pluck="name",
	)
	for batch in create_batch(purge_names, 500):
		frappe.db.delete(
			"Commera Abandoned Checkout Line",
			{"parent": ("in", batch), "parenttype": ABANDONED_CHECKOUT_DOCTYPE},
		)
		frappe.db.delete(ABANDONED_CHECKOUT_DOCTYPE, {"name": ("in", batch)})
		frappe.db.commit()  # nosemgrep: frappe-manual-commit  # daily retention batch


def find_recent_order_for_checkout(checkout) -> str | None:
	sales_order = DocType("Sales Order")
	if checkout.user:
		match_condition = sales_order.owner == checkout.user
	elif checkout.email:
		match_condition = Lower(sales_order.contact_email) == checkout.email.lower()
	else:
		return None
	rows = (
		frappe.qb.from_(sales_order)
		.select(sales_order.name)
		.where(
			(sales_order.order_type == STORE_ORDER_TYPE)
			& (sales_order.docstatus != 2)
			& (sales_order.creation >= checkout.creation)
			& match_condition
		)
		.orderby(sales_order.creation, order=frappe.qb.desc)
		.limit(1)
		.run(pluck=True)
	)
	return rows[0] if rows else None


def emit_abandoned_event(checkout):
	from frappe.automation_engine import emit, is_enabled

	if not is_enabled() or frappe.flags.in_install or frappe.flags.in_migrate:
		return
	emit(
		"commera.checkout_abandoned",
		doc=checkout,
		payload={"abandoned_checkout": checkout.name, "email": checkout.email},
		correlation_key=checkout.name,
	)


def emit_order_placed_event(checkout, sales_order_name: str):
	from frappe.automation_engine import emit, is_enabled

	if not is_enabled() or frappe.flags.in_install or frappe.flags.in_migrate:
		return
	payload = {
		"abandoned_checkout": checkout.name,
		"sales_order": sales_order_name,
		"email": checkout.email,
	}
	emit("commera.order_placed", doc=checkout, payload=payload, correlation_key=checkout.name)
	emit("commera.checkout_recovered", doc=checkout, payload=payload, correlation_key=checkout.name)


def reset_abandoned_wait_if_needed(checkout):
	if checkout.status != "Abandoned":
		return
	if checkout.recovery_email_status not in ("Not Sent", "Scheduled"):
		return
	cancel_pending_waits(checkout.name)
	checkout.status = "In Progress"
	checkout.abandoned_at = None
	checkout.recovery_email_status = "Not Sent"
	checkout.suppression_reason = None


def normalize_email(email: str | None) -> str | None:
	cleaned = cstr(email).strip().lower()
	if not cleaned or not validate_email_address(cleaned):
		return None
	return cleaned


def resolve_session_user(user: str | None, cart_key: str | None = None) -> str | None:
	if user and user != "Guest":
		return user
	if cart_key:
		return None
	if not is_guest():
		return frappe.session.user
	return None


def resolve_customer_name(customer_name: str | None, quotation, user: str | None, checkout) -> str:
	if cstr(customer_name).strip():
		return cstr(customer_name).strip()
	if quotation and cstr(quotation.customer_name).strip():
		return cstr(quotation.customer_name).strip()
	if user:
		full_name = frappe.db.get_value("User", user, "full_name")
		if cstr(full_name).strip():
			return cstr(full_name).strip()
	return cstr(checkout.customer_name).strip()


def build_checkout_snapshot(cart, quotation) -> dict | None:
	if quotation and quotation.get("items"):
		lines = [
			{
				"item_code": row.item_code,
				"item_name": row.item_name or row.item_code,
				"qty": max(cint(row.qty), 1),
				"rate": flt(row.rate),
				"amount": flt(row.amount),
				"attributes": row.get("custom_line_attributes"),
			}
			for row in quotation.items
			# A promotion's free item returns with its paid line, never as a paid line of its own.
			if cint(row.qty) > 0 and not row.get("is_free_item")
		]
		return {
			"lines": lines,
			"currency": quotation.currency,
			"grand_total": flt(quotation.rounded_total or quotation.grand_total or quotation.net_total),
			"discount_codes": quotation.get("custom_discount_codes")
			or (cart.discount_codes if cart else None),
			"market": cart.market if cart else None,
		}
	if cart and cart.get("lines"):
		priced = cart.get_priced_cart()
		lines = [
			{
				"item_code": line["item_code"],
				"item_name": line["title"] or line["item_code"],
				"qty": max(cint(line["qty"]), 1),
				"rate": flt(line["rate"]),
				"amount": flt(line["amount"]),
				"attributes": frappe.as_json(line["attributes"], indent=None)
				if line.get("attributes")
				else None,
			}
			for line in priced.get("lines") or []
			if line.get("selected") and line.get("available") and cint(line.get("qty")) > 0
		]
		return {
			"lines": lines,
			"currency": priced.get("currency"),
			"grand_total": flt(priced.get("total")),
			"discount_codes": cart.discount_codes,
			"market": cart.market,
		}
	return None


def find_open_checkout_name(
	*,
	email: str,
	user: str | None,
	cart_key: str | None,
	cart_name: str | None,
	quotation_name: str | None,
) -> str | None:
	table = DocType(ABANDONED_CHECKOUT_DOCTYPE)
	matchers = []
	if quotation_name:
		matchers.append(table.quotation == quotation_name)
	if cart_name:
		matchers.append(table.cart == cart_name)
	if cart_key:
		matchers.append(table.cart_key == cart_key)
	if user:
		matchers.append(table.user == user)

	if matchers:
		combined = matchers[0]
		for matcher in matchers[1:]:
			combined = combined | matcher
		if match := find_latest_open_checkout(table, combined):
			return match
	if not user:
		# Only signing in proves an email, so a guest who types one finds no checkout by it.
		return None
	guest_by_email = (
		(Lower(table.email) == email) & (table.status == "In Progress") & is_guest_checkout(table)
	)
	return find_latest_open_checkout(table, guest_by_email)


def find_latest_open_checkout(table, condition) -> str | None:
	rows = (
		frappe.qb.from_(table)
		.select(table.name)
		.where(table.status.isin(OPEN_STATUSES) & condition)
		.orderby(table.modified, order=frappe.qb.desc)
		.limit(1)
		.run(pluck=True)
	)
	return rows[0] if rows else None


def find_matching_open_checkouts(sales_order, quotation=None, shopper: str | None = None) -> list[str]:
	table = DocType(ABANDONED_CHECKOUT_DOCTYPE)
	matchers = []
	if quotation and quotation.name:
		matchers.append(table.quotation == quotation.name)
	if quotation and quotation.get("custom_guest_cart_key"):
		matchers.append(table.cart_key == quotation.custom_guest_cart_key)
	if shopper and shopper != "Guest":
		matchers.append(table.user == shopper)
	contact_email = normalize_email(
		sales_order.contact_email or (quotation.contact_email if quotation else None)
	)
	if contact_email:
		matchers.append((Lower(table.email) == contact_email) & is_guest_checkout(table))
	if not matchers:
		return []
	combined = matchers[0]
	for matcher in matchers[1:]:
		combined = combined | matcher
	return (
		frappe.qb.from_(table)
		.select(table.name)
		.where(table.status.isin(OPEN_STATUSES) & combined)
		.run(pluck=True)
	)


def is_guest_checkout(table):
	"""An account's checkout belongs to its user, whatever email somebody else types."""
	return table.user.isnull() | (table.user == "")


def is_linked_cart_emptied(checkout) -> bool:
	if not checkout.cart or not frappe.db.exists("Commera Cart", checkout.cart):
		return False
	return not frappe.db.exists(
		"Commera Cart Line", {"parent": checkout.cart, "parenttype": "Commera Cart", "selected": 1}
	)
