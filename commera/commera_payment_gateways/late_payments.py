import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.utils import escape_html, get_link_to_form
from frappe.utils.user import get_users_with_role

from commera.localization.formatter import email_money
from commera.roles import COMMERA_ADMIN

STORE_OWNER_ROLES = (COMMERA_ADMIN, "System Manager")
LATE_NOTICE_CLAIM_SECONDS = 7 * 86400


def notify_store_owners(doc, method=None, payment_request=None):
	"""`on_late_payment` of a Quotation or Sales Order: tell the store owners by email and in Desk.
	The cart, the order and the request status stay as they are, so nothing is charged twice."""
	try:
		send_late_payment_notice(doc, payment_request)
	except Exception:
		# A failure here must not roll back the receipt and the Error Log the core just recorded.
		frappe.log_error(
			title="Could not notify the store owners of a late payment",
			reference_doctype=doc.doctype,
			reference_name=doc.name,
			defer_insert=True,
		)


def send_late_payment_notice(doc, payment_request):
	owners = get_store_owners()
	subject = _("{0} payment received after the checkout closed: {1} ({2})").format(
		payment_request.gateway, doc.name, payment_request.name
	)
	if not owners or has_late_payment_notice(doc, subject) or not claim_late_payment_notice(payment_request):
		return
	message = get_late_payment_message(doc, payment_request)
	enqueue_create_notification(
		owners,
		{
			"type": "Alert",
			"subject": subject,
			"email_content": message,
			"document_type": doc.doctype,
			"document_name": doc.name,
		},
	)
	if not EmailAccount.find_outgoing(match_by_doctype=doc.doctype):
		# No outgoing email: the Desk notification above is the notice.
		return
	frappe.sendmail(
		recipients=frappe.get_all(
			"User", filters={"name": ("in", owners), "email": ("is", "set")}, pluck="email"
		),
		subject=subject,
		message=message,
		reference_doctype=doc.doctype,
		reference_name=doc.name,
	)


def get_store_owners() -> list[str]:
	return sorted({user for role in STORE_OWNER_ROLES for user in get_users_with_role(role)} - {"Guest"})


def has_late_payment_notice(doc, subject: str) -> bool:
	"""A redelivered callback without a receipt runs the hook again; the owners hear about it once."""
	return bool(
		frappe.db.exists(
			"Notification Log",
			{"document_type": doc.doctype, "document_name": doc.name, "subject": subject},
		)
	)


def claim_late_payment_notice(payment_request) -> bool:
	"""The Notification Log is written by a queued job, so a quick redelivery could pass the check above."""
	key = frappe.cache.make_key(f"commera:late_payment_notice:{payment_request.name}")
	# make_key above scopes the key to the site; plain set is needed for an atomic NX claim.
	if not frappe.cache.set(key, 1, nx=True, ex=LATE_NOTICE_CLAIM_SECONDS):  # nosemgrep
		return False
	# A rollback drops the queued notice and email, so the retry may claim it again.
	frappe.db.after_rollback.add(lambda: frappe.cache.delete(key))
	return True


def get_late_payment_message(doc, payment_request) -> str:
	amount = email_money(payment_request.amount, payment_request.currency_code)
	receipt = escape_html(payment_request.gateway_transaction_ref) or _("Not sent")
	lines = (
		_("A {0} payment of {1} arrived after the checkout closed.").format(payment_request.gateway, amount),
		_("Document: {0}").format(get_link_to_form(doc.doctype, doc.name)),
		_("Receipt: {0}").format(receipt),
		_("Commera did not change the cart or the order. Find the payment in your {0} account.").format(
			payment_request.gateway
		),
		_("Then refund the payment, or make the order yourself."),
	)
	return "".join(f"<p>{line}</p>" for line in lines)


def notify_late_gift_card_shortfall(doc, payment_request, reason: str):
	"""Alert store owners when a delayed split-tender payment settles after gift card funds were spent."""
	try:
		send_gift_card_shortfall_notice(doc, payment_request, reason)
	except Exception:
		frappe.log_error(
			title="Could not notify the store owners of a gift card shortfall",
			reference_doctype=doc.doctype,
			reference_name=doc.name,
			defer_insert=True,
		)


def send_gift_card_shortfall_notice(doc, payment_request, reason: str):
	owners = get_store_owners()
	subject = _("Gift card shortfall after {0} payment: {1} ({2})").format(
		payment_request.gateway, doc.name, payment_request.name
	)
	if not owners or has_late_payment_notice(doc, subject) or not claim_late_payment_notice(payment_request):
		return
	amount = email_money(payment_request.amount, payment_request.currency_code)
	lines = (
		_(
			"A split-tender {0} payment of {1} settled, but the applied gift card could not be debited."
		).format(payment_request.gateway, amount),
		_("Reason: {0}").format(escape_html(reason)),
		_("Document: {0}").format(get_link_to_form(doc.doctype, doc.name)),
		_(
			"No order was placed and no gift card balance was taken below zero. Review and refund the gateway payment."
		),
	)
	message = "".join(f"<p>{line}</p>" for line in lines)
	enqueue_create_notification(
		owners,
		{
			"type": "Alert",
			"subject": subject,
			"email_content": message,
			"document_type": doc.doctype,
			"document_name": doc.name,
		},
	)
	if not EmailAccount.find_outgoing(match_by_doctype=doc.doctype):
		return
	frappe.sendmail(
		recipients=frappe.get_all(
			"User", filters={"name": ("in", owners), "email": ("is", "set")}, pluck="email"
		),
		subject=subject,
		message=message,
		reference_doctype=doc.doctype,
		reference_name=doc.name,
	)
