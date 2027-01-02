import frappe
from frappe.utils import add_to_date, now_datetime

from commera.checkout.stock_holds import STOCK_HOLD_DOCTYPE, release_stock_holds
from commera.discounts.holds import HOLD_DOCTYPE, release_holds

# A gateway that cannot cancel a payment may never report its end.
MAX_HOLD_HOURS = 24


def delete_old_draft_quotations():
	cutoff_time = add_to_date(now_datetime(), hours=-6)

	old_drafts = frappe.get_all(
		"Quotation",
		filters={
			"docstatus": 0,
			"creation": ("<", cutoff_time),
			"order_type": "Shopping Cart",
		},
		pluck="name",
	)
	# A cart with a payment still open is where sync_pending_gateway_payments places the order: keep it
	# until that payment settles, however old the cart itself is.
	paying = set(
		frappe.get_all(
			"Gateway Payment Request",
			filters={"ref_doctype": "Quotation", "ref_docname": ("in", old_drafts), "status": "Pending"},
			pluck="ref_docname",
		)
		if old_drafts
		else ()
	)
	for quotation in old_drafts:
		if quotation in paying:
			continue
		try:
			frappe.delete_doc("Quotation", quotation)
		except Exception as e:
			frappe.log_error(title=f"Error in deleting the quotation {quotation}: {e}")


def sync_pending_gateway_payments():
	"""Settle checkouts the shopper's browser never confirmed, so captured money always reaches an order."""
	# ponytail: a request older than the lookback is left to manual reconciliation. delete_old_draft_
	# quotations keeps the draft cart of a Pending request, so the order can still be placed from it.
	now = now_datetime()
	# Upper bound skips requests too new to have settled - the shopper is likely still on the gateway.
	window = ("between", [add_to_date(now, hours=-6), add_to_date(now, minutes=-10)])
	# Oldest money first: those are the requests closest to losing the draft cart they point at.
	pending_requests = frappe.get_all(
		"Gateway Payment Request",
		filters={"status": "Pending", "creation": window},
		order_by="creation asc",
		pluck="name",
	)
	for payment_request in pending_requests:
		sweep_payment_request(payment_request, "sync_status")

	# An unconfirmed request expired while the gateway still said processing; it may settle later.
	unconfirmed_requests = frappe.get_all(
		"Gateway Payment Request",
		filters={"status": "Expired", "status_reason_code": "unconfirmed", "creation": window},
		pluck="name",
	)
	for payment_request in unconfirmed_requests:
		sweep_payment_request(payment_request, "record_late_payment")


def queue_overdue_discount_holds():
	now = now_datetime()
	if frappe.db.exists(HOLD_DOCTYPE, {"expires_at": ("<=", now)}) or frappe.db.exists(
		STOCK_HOLD_DOCTYPE, {"expires_at": ("<=", now)}
	):
		# The long queue, as in sync_pending_gateway_payments: each payment is a gateway round trip.
		frappe.enqueue(
			"commera.checkout.jobs.close_overdue_discount_holds",
			queue="long",
			job_id="commera_close_overdue_discount_holds",
			deduplicate=True,
		)


def close_overdue_discount_holds():
	"""Close each overdue payment at its gateway first: a payment that stays open must keep its holds."""
	now = now_datetime()
	overdue = ("<=", now)
	requests = sorted(
		set(
			frappe.get_all(
				HOLD_DOCTYPE,
				filters={"expires_at": overdue, "gateway_payment_request": ("is", "set")},
				pluck="gateway_payment_request",
				distinct=True,
			)
		)
		| set(
			frappe.get_all(
				STOCK_HOLD_DOCTYPE,
				filters={"expires_at": overdue, "gateway_payment_request": ("is", "set")},
				pluck="gateway_payment_request",
				distinct=True,
			)
		)
	)
	for payment_request in requests:
		sweep_payment_request(payment_request, "release_if_unpaid")
	release_holds({"expires_at": overdue, "gateway_payment_request": ("is", "not set")})
	release_holds({"expires_at": overdue, "creation": ("<=", add_to_date(now, hours=-MAX_HOLD_HOURS))})
	release_stock_holds({"expires_at": overdue, "gateway_payment_request": ("is", "not set")})
	release_stock_holds({"expires_at": overdue, "creation": ("<=", add_to_date(now, hours=-MAX_HOLD_HOURS))})


def sweep_payment_request(payment_request: str, method: str):
	# Savepoint, not a bare rollback: a full rollback would discard every order the sweep already placed.
	savepoint = f"sweep_{payment_request}"
	try:
		frappe.db.savepoint(savepoint)
		getattr(frappe.get_doc("Gateway Payment Request", payment_request), method)()
		frappe.db.commit()
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		frappe.log_error(
			title="Pending gateway payment sweep failed",
			reference_doctype="Gateway Payment Request",
			reference_name=payment_request,
		)
		frappe.db.commit()
