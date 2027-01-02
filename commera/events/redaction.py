"""Redacts stored order and gift card event snapshots and webhook logs on record erasure."""

from __future__ import annotations

import frappe
from frappe.query_builder import DocType
from frappe.query_builder.functions import Lower
from frappe.utils import cstr, now_datetime

EVENT_DOCTYPE = "Commera Event"
DELIVERY_DOCTYPE = "Commera Event Delivery"
LOG_DOCTYPE = "Commera Webhook Log"


def on_user_after_rename(doc, method=None, old_name=None, new_name=None, merge=False):
	if not frappe.flags.get("in_personal_data_deletion"):
		return
	redact_events_for_user(old_name, renamed_to=new_name or doc.name, email=doc.get("email"))


def on_user_trash(doc, method=None):
	redact_events_for_user(doc.name, email=doc.get("email"))


def on_customer_trash(doc, method=None):
	redact_events_for_customer(doc.name)


def on_address_trash(doc, method=None):
	redact_events_for_address(doc.name)


def redact_events_for_user(
	user_name: str | None,
	*,
	renamed_to: str | None = None,
	email: str | None = None,
) -> int:
	user_ids = _unique_strings([user_name, renamed_to])
	emails = {value.lower() for value in _unique_strings([user_name, email]) if "@" in value}
	if not user_ids and not emails:
		return 0

	customers = _find_customers_for_user(user_ids, emails)
	orders = _find_orders_for_subject(customers=customers, user_ids=user_ids, emails=emails)
	gift_cards = _find_gift_cards_for_subject(customers=customers, orders=orders, emails=emails)
	reference_pairs = [
		*(("Sales Order", name) for name in orders),
		*(("Commera Gift Card", name) for name in gift_cards),
	]
	event_ids = _find_events(
		reference_pairs=reference_pairs,
		owners=user_ids,
		payload_terms=[*emails, *customers],
	)
	return redact_events(event_ids, reference_pairs=reference_pairs)


def redact_events_for_customer(customer_name: str | None) -> int:
	clean_customer = cstr(customer_name).strip()
	if not clean_customer:
		return 0
	orders = _find_orders_for_subject(customers=[clean_customer])
	gift_cards = _find_gift_cards_for_subject(customers=[clean_customer], orders=orders)
	reference_pairs = [
		*(("Sales Order", name) for name in orders),
		*(("Commera Gift Card", name) for name in gift_cards),
	]
	event_ids = _find_events(reference_pairs=reference_pairs, payload_terms=[clean_customer])
	return redact_events(event_ids, reference_pairs=reference_pairs)


def redact_events_for_address(address_name: str | None) -> int:
	clean_address = cstr(address_name).strip()
	if not clean_address:
		return 0
	sales_order = DocType("Sales Order")
	orders = (
		frappe.qb.from_(sales_order)
		.select(sales_order.name)
		.where(
			(sales_order.shipping_address_name == clean_address)
			| (sales_order.customer_address == clean_address)
		)
		.run(pluck=True)
	)
	reference_pairs = [("Sales Order", name) for name in _unique_strings(orders)]
	event_ids = _find_events(reference_pairs=reference_pairs, payload_terms=[clean_address])
	return redact_events(event_ids, reference_pairs=reference_pairs)


def redact_events(
	event_ids: list[str],
	*,
	reference_pairs: list[tuple[str, str]] | None = None,
) -> int:
	unique_events = _unique_strings(event_ids)
	now = now_datetime()

	if unique_events:
		event_table = DocType(EVENT_DOCTYPE)
		(
			frappe.qb.update(event_table)
			.set(event_table.data, None)
			.set(event_table.redacted, 1)
			.where(event_table.name.isin(unique_events))
		).run()

		delivery_table = DocType(DELIVERY_DOCTYPE)
		(
			frappe.qb.update(delivery_table)
			.set(delivery_table.status, "Failed")
			.set(delivery_table.next_retry_at, None)
			.set(delivery_table.finished_at, now)
			.where(
				delivery_table.parent.isin(unique_events) & delivery_table.status.isin(("Queued", "Running"))
			)
		).run()

	_redact_webhook_logs(unique_events, reference_pairs or [])
	return len(unique_events)


def _redact_webhook_logs(event_ids: list[str], reference_pairs: list[tuple[str, str]]) -> None:
	log = DocType(LOG_DOCTYPE)
	condition = None
	if event_ids:
		condition = log.event_id.isin(event_ids)

	grouped_refs: dict[str, list[str]] = {}
	for ref_doctype, ref_name in reference_pairs:
		grouped_refs.setdefault(ref_doctype, []).append(ref_name)
	for ref_doctype, ref_names in grouped_refs.items():
		ref_cond = (log.reference_doctype == ref_doctype) & log.reference_name.isin(ref_names)
		condition = ref_cond if condition is None else (condition | ref_cond)

	if condition is None:
		return

	(
		frappe.qb.update(log)
		.set(log.body, None)
		.set(log.signature, None)
		.set(log.redacted, 1)
		.where(condition)
	).run()
	(
		frappe.qb.update(log)
		.set(log.status, "Failed")
		.set(log.next_retry_at, None)
		.where(condition & (log.status == "Retrying"))
	).run()


def _find_customers_for_user(user_ids: list[str], emails: set[str]) -> list[str]:
	customers: list[str] = []
	if user_ids:
		customers.extend(
			frappe.get_all(
				"Portal User",
				filters={"parenttype": "Customer", "user": ("in", user_ids)},
				pluck="parent",
			)
		)
	if emails:
		customer = DocType("Customer")
		customers.extend(
			frappe.qb.from_(customer)
			.select(customer.name)
			.where(Lower(customer.email_id).isin(list(emails)))
			.run(pluck=True)
		)

	contact_names: list[str] = []
	if user_ids:
		contact_names.extend(frappe.get_all("Contact", filters={"user": ("in", user_ids)}, pluck="name"))
	if emails:
		contact_email = DocType("Contact Email")
		contact_names.extend(
			frappe.qb.from_(contact_email)
			.select(contact_email.parent)
			.where(Lower(contact_email.email_id).isin(list(emails)))
			.run(pluck=True)
		)
	unique_contacts = _unique_strings(contact_names)
	if unique_contacts:
		customers.extend(
			frappe.get_all(
				"Dynamic Link",
				filters={
					"parenttype": "Contact",
					"parent": ("in", unique_contacts),
					"link_doctype": "Customer",
				},
				pluck="link_name",
			)
		)
	return _unique_strings(customers)


def _find_orders_for_subject(
	*,
	customers: list[str] | None = None,
	user_ids: list[str] | None = None,
	emails: set[str] | None = None,
) -> list[str]:
	sales_order = DocType("Sales Order")
	condition = None
	if customers:
		condition = sales_order.customer.isin(customers)
	if user_ids:
		owner_cond = sales_order.owner.isin(user_ids)
		condition = owner_cond if condition is None else (condition | owner_cond)
	if emails:
		email_cond = Lower(sales_order.contact_email).isin(list(emails))
		condition = email_cond if condition is None else (condition | email_cond)
	if condition is None:
		return []
	return _unique_strings(
		frappe.qb.from_(sales_order).select(sales_order.name).where(condition).run(pluck=True)
	)


def _find_gift_cards_for_subject(
	*,
	customers: list[str] | None = None,
	orders: list[str] | None = None,
	emails: set[str] | None = None,
) -> list[str]:
	card = DocType("Commera Gift Card")
	condition = None
	if customers:
		condition = card.customer.isin(customers)
	if orders:
		order_cond = card.sales_order.isin(orders)
		condition = order_cond if condition is None else (condition | order_cond)
	if emails:
		email_list = list(emails)
		email_cond = Lower(card.recipient_email).isin(email_list) | Lower(card.purchaser_email).isin(
			email_list
		)
		condition = email_cond if condition is None else (condition | email_cond)
	if condition is None:
		return []
	return _unique_strings(frappe.qb.from_(card).select(card.name).where(condition).run(pluck=True))


def _find_events(
	*,
	reference_pairs: list[tuple[str, str]] | None = None,
	owners: list[str] | None = None,
	payload_terms: list[str] | None = None,
) -> list[str]:
	event_table = DocType(EVENT_DOCTYPE)
	condition = None

	grouped_refs: dict[str, list[str]] = {}
	for ref_doctype, ref_name in reference_pairs or ():
		grouped_refs.setdefault(ref_doctype, []).append(ref_name)
	for ref_doctype, ref_names in grouped_refs.items():
		ref_cond = (event_table.reference_doctype == ref_doctype) & event_table.reference_name.isin(ref_names)
		condition = ref_cond if condition is None else (condition | ref_cond)

	if owners:
		owner_cond = event_table.owner.isin(owners)
		condition = owner_cond if condition is None else (condition | owner_cond)

	for term in _unique_strings(payload_terms or ()):
		escaped = _escape_like(term)
		term_cond = event_table.data.isnotnull() & event_table.data.like(f"%{escaped}%")
		condition = term_cond if condition is None else (condition | term_cond)

	if condition is None:
		return []
	return _unique_strings(
		frappe.qb.from_(event_table).select(event_table.name).where(condition).run(pluck=True)
	)


def _escape_like(value: str) -> str:
	return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _unique_strings(values) -> list[str]:
	return list(dict.fromkeys(cstr(value).strip() for value in values if cstr(value).strip()))
