# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Checkout and order gift card flags, shippable-item helpers, and digital fulfillment checks."""

from __future__ import annotations

import frappe
from frappe.query_builder.functions import Count
from frappe.utils import create_batch
from frappe.utils.data import cint, cstr, flt

GIFT_CARD_DOCTYPE = "Commera Gift Card"
IN_CLAUSE_CHUNK_SIZE = 500


def is_gift_card_item(item_code: str | None) -> bool:
	code = cstr(item_code).strip()
	if not code:
		return False
	row = frappe.get_cached_value("Item", code, ["commera_is_gift_card", "variant_of"], as_dict=True)
	if not row:
		return False
	if cint(row.commera_is_gift_card):
		return True
	if row.variant_of:
		return bool(cint(frappe.get_cached_value("Item", row.variant_of, "commera_is_gift_card")))
	return False


def get_gift_card_item_codes(item_codes: list[str] | set[str]) -> set[str]:
	codes = list(dict.fromkeys(cstr(code) for code in item_codes if code))
	if not codes:
		return set()

	item = frappe.qb.DocType("Item")
	gift_cards: set[str] = set()
	variants_by_template: dict[str, list[str]] = {}
	for chunk in create_batch(codes, IN_CLAUSE_CHUNK_SIZE):
		rows = (
			frappe.qb.from_(item)
			.select(item.name, item.commera_is_gift_card, item.variant_of)
			.where(item.name.isin(chunk))
			.run(as_dict=True)
		)
		for row in rows:
			if cint(row.commera_is_gift_card):
				gift_cards.add(cstr(row.name))
			elif row.variant_of:
				variants_by_template.setdefault(cstr(row.variant_of), []).append(cstr(row.name))

	if variants_by_template:
		for chunk in create_batch(list(variants_by_template), IN_CLAUSE_CHUNK_SIZE):
			templates = (
				frappe.qb.from_(item)
				.select(item.name)
				.where((item.name.isin(chunk)) & (item.commera_is_gift_card == 1))
				.run(pluck=True)
			)
			for template in templates:
				gift_cards.update(variants_by_template.get(cstr(template), ()))
	return gift_cards


def sync_gift_card_flags(doc, method=None) -> None:
	"""Stamp item-level and document-level gift card flags before pricing and validation."""
	items = doc.get("items") or []
	gift_card_codes = get_gift_card_item_codes([row.item_code for row in items if row.get("item_code")])

	has_gift_card = False
	all_gift_cards = bool(items)
	for row in items:
		is_gift_card = cint(cstr(row.get("item_code")) in gift_card_codes)
		if row.meta.has_field("commera_is_gift_card"):
			row.commera_is_gift_card = is_gift_card
		if is_gift_card:
			has_gift_card = True
		else:
			all_gift_cards = False

	if doc.meta.has_field("commera_contains_gift_card"):
		doc.commera_contains_gift_card = cint(has_gift_card)
	if doc.meta.has_field("commera_digital_only"):
		doc.commera_digital_only = cint(all_gift_cards)


def has_gift_card_items(doc) -> bool:
	if not doc:
		return False
	if cint(doc.get("commera_contains_gift_card")):
		return True
	items = doc.get("items") or []
	if not items:
		return False
	if any(cint(row.get("commera_is_gift_card")) for row in items):
		return True
	gift_card_codes = get_gift_card_item_codes([row.item_code for row in items if row.get("item_code")])
	return bool(gift_card_codes)


def is_digital_only_doc(doc) -> bool:
	if not doc:
		return False
	if cint(doc.get("commera_digital_only")):
		return True
	items = doc.get("items") or []
	if not items:
		return False
	gift_card_codes = get_gift_card_item_codes([row.item_code for row in items if row.get("item_code")])
	return all(
		cint(row.get("commera_is_gift_card")) or cstr(row.get("item_code")) in gift_card_codes
		for row in items
	)


def get_shippable_items(doc) -> list:
	items = doc.get("items") or []
	if not items:
		return []
	gift_card_codes = get_gift_card_item_codes([row.item_code for row in items if row.get("item_code")])
	return [
		row
		for row in items
		if not cint(row.get("commera_is_gift_card")) and cstr(row.get("item_code")) not in gift_card_codes
	]


def get_shippable_base_net_total(doc) -> float:
	if not has_gift_card_items(doc):
		return flt(doc.get("base_net_total"))
	if is_digital_only_doc(doc):
		return 0.0
	return flt(
		sum(
			flt(
				row.get("base_net_amount")
				if row.get("base_net_amount") is not None
				else row.get("base_amount")
			)
			for row in get_shippable_items(doc)
		),
		2,
	)


def get_shippable_net_total(doc) -> float:
	if not has_gift_card_items(doc):
		return flt(doc.get("net_total"))
	if is_digital_only_doc(doc):
		return 0.0
	return flt(
		sum(
			flt(row.get("net_amount") if row.get("net_amount") is not None else row.get("amount"))
			for row in get_shippable_items(doc)
		),
		2,
	)


def get_shippable_net_weight(doc) -> float:
	if not has_gift_card_items(doc):
		return flt(doc.get("total_net_weight"))
	if is_digital_only_doc(doc):
		return 0.0
	return flt(sum(flt(row.get("total_weight")) for row in get_shippable_items(doc)), 3)


def are_order_gift_cards_fulfilled(sales_order_name: str, gift_card_lines: list) -> bool:
	"""True once every purchased gift card unit on the order has an issued Commera Gift Card record."""
	if not gift_card_lines:
		return False
	expected_by_line = {cstr(line.name): cint(line.qty) for line in gift_card_lines if cint(line.qty) > 0}
	if not expected_by_line:
		return False

	card = frappe.qb.DocType(GIFT_CARD_DOCTYPE)
	rows = (
		frappe.qb.from_(card)
		.select(card.sales_order_item, Count(card.name).as_("issued"))
		.where((card.sales_order == sales_order_name) & card.sales_order_item.isin(list(expected_by_line)))
		.groupby(card.sales_order_item)
		.run(as_dict=True)
	)
	issued_by_line = {cstr(row.sales_order_item): cint(row.issued) for row in rows}
	return all(issued_by_line.get(line_name, 0) >= qty for line_name, qty in expected_by_line.items())
