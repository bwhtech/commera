# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import create_batch, fmt_money, now, nowdate
from frappe.utils.data import cint, cstr, flt

from commera.catalog.base_prices import clear_template_price_cache, get_public_rates, get_todays_price_rows
from commera.events.catalog_events import add_changed_products
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE
from commera.search.price_sync import queue_price_reindex

PRODUCT_DOCTYPE = "Style Attribute Variant"
# Above this many inserts the request would outlive the gateway timeout, so it moves to a worker.
BACKGROUND_INSERT_THRESHOLD = 200
JOB_COMMIT_CHUNK_SIZE = 500
PROGRESS_COMMIT_CHUNK_SIZE = 50


def get_selling_price_lists() -> tuple[str, str]:
	settings = frappe.get_cached_doc("Commera Settings")
	if not settings.default_price_list or not settings.sale_price_list:
		frappe.throw(_("Set Default Price List and Sale Price List in Commera Settings first."))
	return settings.default_price_list, settings.sale_price_list


def get_base_price_rows_by_key(item_codes, price_lists) -> dict:
	"""Today's Item Price row per (item_code, price_list) for price editors."""
	return {
		(cstr(row.item_code), row.price_list): row for row in get_todays_price_rows(item_codes, price_lists)
	}


def get_size_item_codes(item_template, style_attribute_variant_list=None) -> list[str]:
	"""Every leaf size Item under this template, derived server-side."""
	style_attribute_variant = frappe.qb.DocType(PRODUCT_DOCTYPE)
	color_size_item = frappe.qb.DocType("Color Size Item")
	item = frappe.qb.DocType("Item")

	variant_name_chunks = (
		create_batch(list(style_attribute_variant_list), IN_CLAUSE_CHUNK_SIZE)
		if style_attribute_variant_list
		else [None]
	)

	found = []
	for variant_name_chunk in variant_name_chunks:
		query = (
			frappe.qb.from_(style_attribute_variant)
			.inner_join(color_size_item)
			.on(
				(color_size_item.parent == style_attribute_variant.name)
				& (color_size_item.parenttype == PRODUCT_DOCTYPE)
			)
			.inner_join(item)
			.on(item.name == color_size_item.item_code)
			.select(item.name)
			.distinct()
			.where(
				(style_attribute_variant.item_style == item_template)
				& ((item.variant_of == item_template) | (item.name == item_template))
			)
		)
		if variant_name_chunk is not None:
			query = query.where(style_attribute_variant.name.isin(variant_name_chunk))
		# Item Price.item_code is Data, so an autoincrement-named Item returns an int and needs cstr.
		found.extend(cstr(row.name) for row in query.run(as_dict=True))

	return list(dict.fromkeys(found))


def get_default_rates(item_codes) -> dict[str, float]:
	if not item_codes:
		return {}

	default_price_list, _sale_price_list = get_selling_price_lists()
	price_rows_by_key = get_base_price_rows_by_key(item_codes, [default_price_list])
	return {
		item_code: flt(row.price_list_rate) for (item_code, _price_list), row in price_rows_by_key.items()
	}


def get_selling_rates(item_codes) -> dict[str, float]:
	"""What a shopper pays: the sale rate where set, else the default list rate."""
	if not item_codes:
		return {}

	default_price_list, sale_price_list = get_selling_price_lists()
	price_rows_by_key = get_base_price_rows_by_key(item_codes, [default_price_list, sale_price_list])

	rates = {}
	for (item_code, price_list), row in price_rows_by_key.items():
		if price_list == sale_price_list:
			rates[item_code] = flt(row.price_list_rate)
		elif price_list == default_price_list:
			rates.setdefault(item_code, flt(row.price_list_rate))
	return rates


def get_size_prices(item_codes) -> dict[str, dict[str, float | None]]:
	if not item_codes:
		return {}

	default_price_list, sale_price_list = get_selling_price_lists()
	price_rows_by_key = get_base_price_rows_by_key(item_codes, [default_price_list, sale_price_list])

	prices = {}
	for (item_code, price_list), row in price_rows_by_key.items():
		bucket = prices.setdefault(item_code, {"default_rate": None, "sale_rate": None})
		if price_list == default_price_list:
			bucket["default_rate"] = flt(row.price_list_rate)
		elif price_list == sale_price_list:
			bucket["sale_rate"] = flt(row.price_list_rate)
	return prices


def get_buyable_rates(item_codes: list) -> dict[str, float]:
	"""Today's storefront rate per item (template rows included): sale list, else default list."""
	settings = frappe.get_cached_doc("Commera Settings")
	sale_rates, default_rates = {}, {}
	for row in get_public_rates(item_codes, [settings.default_price_list, settings.sale_price_list]):
		rates = sale_rates if row.price_list == settings.sale_price_list else default_rates
		rates[cstr(row.item_code)] = flt(row.rate)
	return {**default_rates, **sale_rates}


def get_item_templates_by_item_code(item_codes) -> dict[str, str]:
	"""Batched hop from sellable size item codes up to their product templates."""
	if not item_codes:
		return {}

	color_size_item = frappe.qb.DocType("Color Size Item")
	variant = frappe.qb.DocType(PRODUCT_DOCTYPE)
	configurator = frappe.qb.DocType("Style Attribute Configurator")
	templates = {}
	for chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		rows = (
			frappe.qb.from_(color_size_item)
			.join(variant)
			.on(variant.name == color_size_item.parent)
			.join(configurator)
			.on(configurator.name == variant.configurator)
			.select(color_size_item.item_code, configurator.item_template)
			.where(color_size_item.parenttype == PRODUCT_DOCTYPE)
			.where(color_size_item.item_code.isin(chunk))
			.run()
		)
		for row in rows:
			templates[row[0]] = row[1]
	return templates


def upsert_item_prices(
	rate_by_key: dict[tuple[str, str], float],
	*,
	item_template: str | None = None,
	overwrite_existing: bool = True,
	allow_background: bool = False,
	commit_in_chunks: bool = False,
	on_progress=None,
) -> dict[str, int]:
	"""Create or update selling Item Price rows, enforcing compare-at >= sale and cache invalidation."""
	counts = {"created": 0, "updated": 0, "skipped": 0, "queued": 0}
	if not rate_by_key:
		return counts

	default_price_list, sale_price_list = get_selling_price_lists()
	item_codes = list(dict.fromkeys(cstr(item_code) for item_code, _price_list in rate_by_key))
	normalized = {
		(cstr(item_code), price_list): flt(rate) for (item_code, price_list), rate in rate_by_key.items()
	}
	price_lists = list(
		dict.fromkeys(
			price_list
			for price_list in (
				default_price_list,
				sale_price_list,
				*(price_list for _item_code, price_list in normalized),
			)
			if price_list
		)
	)
	existing_price_by_key = get_base_price_rows_by_key(item_codes, price_lists)
	check_compare_at_not_below_price(existing_price_by_key, normalized, overwrite_existing)

	price_rows_to_insert = []
	stale_by_rate: dict[float, list] = {}
	for (item_code, price_list), rate in normalized.items():
		existing_price = existing_price_by_key.get((item_code, price_list))
		if not existing_price:
			price_rows_to_insert.append(
				{"item_code": item_code, "price_list": price_list, "price_list_rate": rate}
			)
		elif overwrite_existing and flt(existing_price.price_list_rate) != rate:
			stale_by_rate.setdefault(rate, []).append(existing_price)
		else:
			counts["skipped"] += 1

	for rate, stale_prices in stale_by_rate.items():
		counts["updated"] += set_item_price_rate(stale_prices, rate)

	if counts["updated"] and item_template:
		add_changed_products([item_template], "price")

	if allow_background and len(price_rows_to_insert) > BACKGROUND_INSERT_THRESHOLD:
		frappe.enqueue(
			"commera.catalog.pricing.insert_item_prices_in_background",
			queue="long",
			timeout=1800,
			enqueue_after_commit=True,
			item_template=item_template,
			price_rows=price_rows_to_insert,
		)
		counts["queued"] = len(price_rows_to_insert)
	else:
		counts["created"] = insert_item_prices(
			price_rows_to_insert, commit_in_chunks=commit_in_chunks, on_progress=on_progress
		)

	return counts


def check_compare_at_not_below_price(existing_price_by_key, new_rate_by_key, overwrite_existing=True):
	from commera.gift_cards.products import validate_gift_card_price_updates

	validate_gift_card_price_updates(existing_price_by_key, new_rate_by_key, overwrite_existing)
	default_price_list, sale_price_list = get_selling_price_lists()
	rate_by_key = {key: flt(row.price_list_rate) for key, row in existing_price_by_key.items()}
	written_rate_by_key = {
		key: flt(rate)
		for key, rate in new_rate_by_key.items()
		if overwrite_existing or key not in rate_by_key
	}
	rate_by_key.update(written_rate_by_key)

	for (item_code, price_list), compare_at in written_rate_by_key.items():
		price = rate_by_key.get((item_code, sale_price_list))
		# Equal passes: an empty Price is saved as the discounted price on both lists.
		if price_list == default_price_list and price and compare_at < price:
			frappe.throw(
				_("Price ({0}) must be higher than the discounted price ({1}) for {2}.").format(
					fmt_money(compare_at), fmt_money(price), item_code
				),
				title=_("Invalid price"),
			)


def set_item_price_rate(prices, rate) -> int:
	"""Chunked SQL update bypassing Item Price hooks, so reindex and cache clears run here."""
	if not prices:
		return 0

	item_price = frappe.qb.DocType("Item Price")
	for price_chunk in create_batch(prices, IN_CLAUSE_CHUNK_SIZE):
		(
			frappe.qb.update(item_price)
			.set(item_price.price_list_rate, rate)
			.set(item_price.modified, now())
			.set(item_price.modified_by, frappe.session.user)
			.where(item_price.name.isin([price.price_name for price in price_chunk]))
		).run()
	queue_price_reindex((cstr(price.item_code), price.price_list) for price in prices)
	clear_template_price_cache()
	return len(prices)


def insert_item_prices(price_rows, commit_in_chunks=False, on_progress=None) -> int:
	"""Insert through the document API so ERPNext's Item Price validation still runs."""
	if not price_rows:
		if on_progress:
			on_progress(0, 0)
		return 0

	stock_uom_by_item_code = get_stock_uoms({row["item_code"] for row in price_rows})
	total = len(price_rows)
	chunk_size = PROGRESS_COMMIT_CHUNK_SIZE if on_progress else JOB_COMMIT_CHUNK_SIZE
	created_count = 0
	for price_row_chunk in create_batch(price_rows, chunk_size):
		for price_row in price_row_chunk:
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": price_row["item_code"],
					"price_list": price_row["price_list"],
					"price_list_rate": price_row["price_list_rate"],
					"selling": 1,
					# Expired and future rows stay untouched, matching ERPNext's insert_item_price.
					"valid_from": nowdate(),
					# ERPNext keys duplicate-price checks on uom; blank makes edits look like new rows.
					"uom": stock_uom_by_item_code.get(price_row["item_code"]),
				}
			).insert()
			created_count += 1
		if commit_in_chunks:
			# nosemgrep: frappe-manual-commit  # job only — a mid-run crash keeps the chunks already priced
			frappe.db.commit()
		if on_progress:
			on_progress(created_count, total)

	return created_count


def insert_item_prices_in_background(item_template, price_rows):
	created_count = insert_item_prices(price_rows, commit_in_chunks=True)
	if item_template:
		add_pricing_comment(
			item_template, {"created": created_count, "updated": 0, "skipped": 0, "queued": 0}
		)
	# nosemgrep: frappe-manual-commit  # job only — the worker's transaction is nobody else's to commit
	frappe.db.commit()


def get_stock_uoms(item_codes) -> dict[str, str]:
	stock_uom_by_item_code = {}
	for item_code_chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		for item_row in frappe.get_all(
			"Item", filters={"name": ["in", item_code_chunk]}, fields=["name", "stock_uom"]
		):
			stock_uom_by_item_code[cstr(item_row.name)] = item_row.stock_uom
	return stock_uom_by_item_code


def add_pricing_comment(item_template, counts):
	"""Set-based updates bypass versioning, so the template item carries the audit trail instead."""
	if not (counts["created"] or counts["updated"] or counts["queued"]):
		return

	frappe.get_doc("Item", item_template).add_comment(
		"Comment",
		_("Bulk pricing by {0}: {1} created, {2} updated, {3} skipped, {4} queued").format(
			frappe.session.user, counts["created"], counts["updated"], counts["skipped"], counts["queued"]
		),
	)


def require_variant_pricing_permissions(item_template: str) -> None:
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)
	frappe.has_permission("Item Price", ptype="create", throw=True)
	frappe.has_permission("Item Price", ptype="write", throw=True)


def apply_variant_prices(
	item_template: str,
	default_rate: float | str | None = None,
	sale_rate: float | str | None = None,
	overwrite_existing: int | str = 0,
	style_attribute_variant_list: list[str] | str | None = None,
	*,
	item_codes: list[str] | None = None,
	allow_background: bool = True,
	commit_in_chunks: bool = False,
	on_progress=None,
) -> dict:
	"""Price every size Item under a template; non-positive rates leave that price list untouched."""
	from commera.gift_cards.products import check_price_is_editable

	require_variant_pricing_permissions(item_template)
	check_price_is_editable(item_template)
	if style_attribute_variant_list:
		style_attribute_variant_list = frappe.parse_json(style_attribute_variant_list)

	default_price_list, sale_price_list = get_selling_price_lists()
	rate_by_price_list = {
		price_list: flt(rate)
		for price_list, rate in ((default_price_list, default_rate), (sale_price_list, sale_rate))
		if flt(rate) > 0
	}

	counts = {"created": 0, "updated": 0, "skipped": 0, "queued": 0}
	if not rate_by_price_list:
		return counts

	target_codes = (
		list(dict.fromkeys(cstr(code) for code in item_codes))
		if item_codes is not None
		else get_size_item_codes(item_template, style_attribute_variant_list)
	)
	if not target_codes:
		return counts

	rate_by_key = {
		(item_code, price_list): rate
		for price_list, rate in rate_by_price_list.items()
		for item_code in target_codes
	}
	counts = upsert_item_prices(
		rate_by_key,
		item_template=item_template,
		overwrite_existing=bool(cint(overwrite_existing)),
		allow_background=allow_background,
		commit_in_chunks=commit_in_chunks,
		on_progress=on_progress,
	)
	add_pricing_comment(item_template, counts)
	return counts
