"""Translated titles for the search index: one per published language besides the default.
Every engine searches them through each record's `content`."""

import json

import frappe
from frappe.utils import create_batch
from frappe.utils.background_jobs import get_job_status
from frappe.utils.data import sha256_hash
from rq.job import JobStatus

from commera.localization.content import BATCH_SIZE, DOCTYPE, SHOP_WIDE, get_lookup_market, translate
from commera.localization.languages import Language, StorefrontLanguages
from commera.localization.markets import StorefrontMarkets
from commera.localization.resolver import Localization, get_localization
from commera.search import price_seq
from commera.search.price_markets import fresh_markets, price_generation

# The field the index takes its title from, by indexed doctype.
TITLE_FIELDS = {"Style Attribute Variant": "display_name", "Commera Collection": "title"}
INDEXED_DOCTYPES = tuple(TITLE_FIELDS)
# Bump when the index's tables change shape: a partial build of the old shape then restarts.
INDEX_SHAPE = 2


def get_translated_titles(doctype: str, records: list) -> dict:
	"""{name: {language: title}} for every search language. One translation query per language and
	500 records. A title equal to the record's own adds nothing, so it is left out."""
	languages = StorefrontLanguages.load()
	title_field = TITLE_FIELDS[doctype]
	titles = {record.name: {} for record in records}
	for language in get_search_languages(languages):
		localization = Localization(
			language=language,
			default_language=languages.default,
			available_languages=tuple(languages.published),
			root_prefix="",
		)
		translated = translate(records, [title_field], localization, doctype)
		for record, values in zip(records, translated, strict=True):
			title = values[title_field].value
			if title and title != record.get(title_field):
				titles[record.name][language.code] = title
	return titles


def get_market_titles(doctype: str, names: list) -> dict:
	"""{name: {market: text}}: the titles each market overrides, in every published language. Only
	that market's searches match them, so they stay out of the record's own `content`."""
	codes = [language.code for language in StorefrontLanguages.load().published]
	texts = {}
	for batch in create_batch([name for name in names if name], BATCH_SIZE):
		rows = frappe.get_all(
			DOCTYPE,
			filters={
				"reference_doctype": doctype,
				"reference_name": ("in", batch),
				"reference_field": TITLE_FIELDS[doctype],
				"language": ("in", codes),
				"market": ("is", "set"),
				"translated_value": ("is", "set"),
			},
			fields=["reference_name", "market", "translated_value"],
			order_by="language asc",
		)
		for row in rows:
			titles = texts.setdefault(row.reference_name, {}).setdefault(row.market, [])
			if row.translated_value not in titles:
				titles.append(row.translated_value)
	return {
		name: {market: " ".join(titles) for market, titles in markets.items()}
		for name, markets in texts.items()
	}


def get_search_markets() -> list[str]:
	"""The markets whose titles a search of this request matches: shop-wide, and its own market."""
	return list(dict.fromkeys((SHOP_WIDE, get_lookup_market(get_localization().market))))


def reindex_market_records(market: str):
	"""Commera Market on_trash, before its translations go: reindex each record that held its titles."""
	from commera.search.sync import enqueue_upsert_many

	for doctype, title_field in TITLE_FIELDS.items():
		filters = {"reference_doctype": doctype, "reference_field": title_field, "market": market}
		names = frappe.get_all(DOCTYPE, filters=filters, pluck="reference_name", distinct=True)
		enqueue_upsert_many(doctype, names)


def get_search_languages(languages: StorefrontLanguages | None = None) -> list[Language]:
	"""The published languages the index holds titles for. The default one is the record's own."""
	languages = languages or StorefrontLanguages.load()
	return [language for language in languages.published if language != languages.default]


def on_translation_change(doc, method=None):
	"""Content Translation on_update and on_trash: reindex each record whose search title changed."""
	from commera.search.sync import enqueue_upsert

	languages = StorefrontLanguages.load()
	codes = {language.code for language in get_search_languages(languages)}
	# A market overrides the default language too.
	market_codes = {language.code for language in languages.published}
	# An edit can move a translation to another record or language: the old record drops its title.
	records = {
		(version.reference_doctype, version.reference_name)
		for version in (doc.get_doc_before_save(), doc)
		if version and is_search_title(version, market_codes if version.market else codes)
	}
	for doctype, name in sorted(records):
		enqueue_upsert(doctype, name)


def is_search_title(translation, codes: set[str]) -> bool:
	return (
		TITLE_FIELDS.get(translation.reference_doctype) == translation.reference_field
		and translation.language in codes
	)


def search_languages_changed(before, after) -> bool:
	"""Whether a Commera Settings save changed the default or the languages the index holds titles for."""
	return before is not None and index_languages(before) != index_languages(after)


def index_languages(settings) -> tuple[str, list[str]]:
	languages = StorefrontLanguages.from_settings(settings)
	return languages.default.code, [language.code for language in get_search_languages(languages)]


def index_generation(settings=None, markets: StorefrontMarkets | None = None) -> str:
	"""A hash of the languages and prices a full build indexes. A build compares it at its start and end."""
	settings = settings or frappe.get_cached_doc("Commera Settings")
	generation = [INDEX_SHAPE, index_languages(settings), price_generation(settings, markets)]
	return sha256_hash(json.dumps(generation))


def fresh_index_generation() -> str:
	"""index_generation from the database. The worker's own caches can predate another worker's save."""
	settings = frappe.get_doc("Commera Settings")
	return index_generation(settings, fresh_markets(settings))


def rebuild_if_generation_changes(engine, generation: str, job_id: str):
	"""After a build, rebuild again if the languages or prices changed while it ran."""
	# A settings save during the build saw its job as started, and dedupe dropped that save's rebuild.
	price_seq.refresh_snapshot()
	if fresh_index_generation() == generation:
		return
	# Only a queued build reads the new settings. This build's own job still counts as started.
	if get_job_status(job_id) != JobStatus.QUEUED:
		engine.enqueue_full_rebuild()
