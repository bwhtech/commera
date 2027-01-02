# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint, create_batch
from frappe.utils.data import cstr

from commera.catalog.collection_products import variant_in_collections
from commera.catalog.option_rules import DEFAULT_OPTION_VALUE
from commera.catalog.pricing import get_buyable_rates
from commera.events.catalog_events import add_changed_products
from commera.events.outbox import get_event_handlers
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE
from commera.search.sync import enqueue_upsert_many
from commera.storefront.cache import bump_catalog

PRODUCT_DOCTYPE = "Style Attribute Variant"


def get_publish_blockers(variant_names: list) -> dict[str, list[str]]:
	"""Reasons each variant cannot go live yet: missing sizes or unpriced sizes."""
	if not variant_names:
		return {}

	item_codes_by_variant = {name: [] for name in variant_names}
	for chunk in create_batch(list(item_codes_by_variant), IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Color Size Item",
			filters={"parent": ["in", chunk], "parenttype": PRODUCT_DOCTYPE},
			fields=["parent", "item_code"],
		):
			item_codes_by_variant[row.parent].append(cstr(row.item_code))

	rates = get_buyable_rates([code for codes in item_codes_by_variant.values() for code in codes])
	blockers = {}
	for name, item_codes in item_codes_by_variant.items():
		if not item_codes:
			blockers[name] = [_("Add at least one size")]
		elif any(rates.get(item_code, 0) <= 0 for item_code in item_codes):
			blockers[name] = [_("Add a price before publishing")]
		else:
			blockers[name] = []
	return blockers


def get_unpublishable_options(limit: int = 5) -> list[dict]:
	"""Draft variants that cannot go live yet with their reasons; limit=0 returns all."""
	variants = frappe.get_all(
		PRODUCT_DOCTYPE,
		filters={"is_published": 0},
		fields=["name", "configurator", "attribute_value", "display_name"],
		order_by="modified desc",
	)
	if not variants:
		return []

	blockers_by_variant = get_publish_blockers([row.name for row in variants])
	templates_by_configurator = {
		row.name: row.item_template
		for row in frappe.get_all(
			"Style Attribute Configurator",
			filters={"name": ["in", list({row.configurator for row in variants if row.configurator})]},
			fields=["name", "item_template"],
		)
	}
	titles = get_product_titles(list(set(templates_by_configurator.values())))

	blocked = []
	for row in variants:
		blockers = blockers_by_variant[row.name]
		if not blockers:
			continue

		template = templates_by_configurator.get(row.configurator)
		if not template:
			continue

		blocked.append(
			{
				"variant": row.name,
				"product": template,
				"title": titles.get(template) or template,
				"option": row.attribute_value or row.display_name,
				"blockers": blockers,
			}
		)
		if cint(limit) and len(blocked) >= cint(limit):
			break

	return blocked


def get_variants_to_publish(publish, names=None, item_groups=None, require_complete=True) -> list[str]:
	"""Variants whose `is_published` this call flips; readiness is checked only when publishing."""
	variant = frappe.qb.DocType(PRODUCT_DOCTYPE)

	found = []
	for name_chunk in chunked(names):
		for item_group_chunk in chunked(item_groups):
			query = frappe.qb.from_(variant).select(variant.name).distinct()
			query = query.where(variant.is_published == (0 if publish else 1))
			if name_chunk is not None:
				query = query.where(variant.name.isin(name_chunk))
			if item_group_chunk is not None:
				query = query.where(variant_in_collections(variant, item_group_chunk))
			found.extend(row.name for row in query.run(as_dict=True))

	found = list(dict.fromkeys(found))
	if publish and require_complete:
		blockers = get_publish_blockers(found)
		found = [name for name in found if not blockers[name]]
	return found


def get_writable_variants(names: list[str]) -> list[str]:
	return [name for name in names if frappe.has_permission(PRODUCT_DOCTYPE, "write", doc=name)]


def save_publish_state(publish, changed_names) -> list[str]:
	"""Bulk-write `is_published` and sync search index since `frappe.db.set_value` skips doc events."""
	announce_products = bool(get_event_handlers("product_updated"))
	item_templates = set()
	for chunk in create_batch(changed_names, IN_CLAUSE_CHUNK_SIZE):
		frappe.db.set_value(PRODUCT_DOCTYPE, {"name": ["in", chunk]}, {"is_published": publish})
		if announce_products:
			item_templates.update(
				frappe.get_all(
					PRODUCT_DOCTYPE, filters={"name": ["in", chunk]}, pluck="item_style", distinct=True
				)
			)

	# set_value fires no doc events, so clear what on_update would: cached docs and cached pages.
	for name in changed_names:
		frappe.clear_document_cache(PRODUCT_DOCTYPE, name)
	if changed_names:
		bump_catalog()
	enqueue_upsert_many(PRODUCT_DOCTYPE, changed_names)
	add_changed_products(item_templates, "published")

	return changed_names


def publish_variants(publish, names=None, item_groups=None) -> list[str]:
	return save_publish_state(publish, get_variants_to_publish(publish, names=names, item_groups=item_groups))


def publish_drafts(drafts) -> dict:
	"""Publish ready draft variants and report blockers for any drafts left behind."""
	writable = set(get_writable_variants([draft.name for draft in drafts]))
	drafts = [draft for draft in drafts if draft.name in writable]
	blockers = get_publish_blockers([draft.name for draft in drafts])
	ready = [draft.name for draft in drafts if not blockers[draft.name]]
	published = set(publish_variants(1, names=ready)) if ready else set()

	reasons_by_product = {}
	for draft in drafts:
		if draft.name in published:
			continue
		reasons = reasons_by_product.setdefault(draft.item_style, [])
		# A product without colors sells on a hidden placeholder, never named to the seller.
		is_named = cstr(draft.attribute_value).casefold() != DEFAULT_OPTION_VALUE.casefold()
		for blocker in blockers[draft.name] or [_("Not ready to publish yet")]:
			reason = f"{draft.attribute_value}: {blocker}" if is_named else blocker
			if reason not in reasons:
				reasons.append(reason)

	titles = get_product_titles(list(reasons_by_product))
	return {
		"published": len({draft.item_style for draft in drafts} - set(reasons_by_product)),
		"not_published": [
			{
				"item_template": item_template,
				"title": titles.get(item_template, item_template),
				"reasons": reasons,
			}
			for item_template, reasons in reasons_by_product.items()
		],
	}


def chunked(values):
	"""Batches small enough for one IN clause, or [None] when unfiltered."""
	if values is None:
		return [None]
	return create_batch(list(values), IN_CLAUSE_CHUNK_SIZE)


def get_product_titles(item_templates) -> dict[str, str]:
	titles = {}
	for chunk in create_batch(item_templates, IN_CLAUSE_CHUNK_SIZE):
		titles.update(
			frappe.get_all(
				"Item", filters={"name": ["in", chunk]}, fields=["name", "item_name"], as_list=True
			)
		)
	return titles
