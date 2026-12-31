"""Keep product records fresh when the Item or Configurator they copy fields from changes."""

import frappe

from commera.catalog.collection_products import variant_in_collections
from commera.platform.transaction_batch import get_transaction_batch
from commera.search.record_builder import (
	ITEM_FIELDS,
	fields_by_doctype,
	get_configured_content_fields,
	union_fields,
)
from commera.search.sync import enqueue_upsert_many, skip_batch_sync

PRODUCT_DOCTYPE = "Style Attribute Variant"
# The variant field that links each source doctype to its variants.
SOURCE_LINK_FIELDS = {"Item": "item_style", "Style Attribute Configurator": "configurator"}
PENDING_VARIANTS_FLAG = "commera_search_source_variants"


def on_source_change(doc, method=None):
	"""on_change runs after save and after db_set; a new source has no variants yet."""
	if doc.flags.in_insert:
		return
	# Without a snapshot nothing tells what changed, so reindex.
	if not doc.get_doc_before_save() or search_fields_changed(doc):
		queue_variants_of(doc)


def on_source_rename(doc, method=None, old=None, new=None, merge=False):
	# Records keep the Item name in their product detail.
	queue_variants_of(doc)


def on_collection_rename(doc, method=None, old=None, new=None, merge=False):
	if skip_batch_sync():
		return
	variant = frappe.qb.DocType(PRODUCT_DOCTYPE)
	queue_variants(
		frappe.qb.from_(variant)
		.select(variant.name)
		.where((variant.is_published == 1) & variant_in_collections(variant, [new]))
		.run(pluck=True)
	)


def search_fields_changed(doc):
	return any(doc.has_value_changed(field) for field in source_fields(doc.doctype))


def source_fields(doctype):
	"""The fields of `doctype` that product records copy."""
	configured = fields_by_doctype(get_configured_content_fields(), doctype)
	return union_fields(ITEM_FIELDS if doctype == "Item" else [], configured)


def queue_variants_of(doc):
	# Blind to in_import: no importer re-syncs the variants of the sources it saved.
	if skip_batch_sync():
		return
	queue_variants(
		frappe.get_all(
			PRODUCT_DOCTYPE,
			filters={SOURCE_LINK_FIELDS[doc.doctype]: doc.name, "is_published": 1},
			pluck="name",
		)
	)


def queue_variants(variants):
	"""Reindex `variants` once, after this transaction commits."""
	if variants:
		get_transaction_batch(PENDING_VARIANTS_FLAG, set, enqueue_pending_variants).update(variants)


def enqueue_pending_variants():
	variants = frappe.local.flags.pop(PENDING_VARIANTS_FLAG, None)
	if variants:
		enqueue_upsert_many(PRODUCT_DOCTYPE, sorted(variants))
