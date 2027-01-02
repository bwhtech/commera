import difflib
import os
import sqlite3
from contextlib import closing
from typing import ClassVar

import frappe
from frappe.search.sqlite_search import (
	FREQUENCY_BOOST_FACTOR,
	MAX_EDIT_DISTANCE,
	MAX_FREQUENCY_BOOST,
	MAX_RERANK_CANDIDATES,
	MAX_SPELLING_SUGGESTIONS,
	MIN_SIMILARITY_THRESHOLD,
	MIN_WORD_LENGTH,
	SIMILARITY_SEQUENCE_WEIGHT,
	SIMILARITY_TRIGRAM_WEIGHT,
	SQLiteSearch,
	strip_surrogates,
)
from frappe.utils import create_batch, flt

from commera.localization.content import SHOP_WIDE
from commera.localization.languages import StorefrontLanguages
from commera.search import price_seq
from commera.search.arabic import arabic_search_forms, arabic_word_forms, is_arabic_query
from commera.search.engine import (
	CARD_COLUMNS,
	MIN_QUERY_LENGTH,
	SearchEngineBase,
	bound_search_query,
	empty_facets,
	empty_typeahead,
	is_query_too_short,
)
from commera.search.price_markets import (
	PRICE_COLUMNS,
	all_card_prices,
	get_price_market,
	get_price_markets,
)
from commera.search.record_builder import (
	build_category_search_records,
	build_product_search_records,
)
from commera.search.translations import (
	get_search_markets,
	index_generation,
	rebuild_if_generation_changes,
)

PRODUCT_DOCTYPE = "Style Attribute Variant"
CATEGORY_DOCTYPE = "Commera Collection"
FACET_COLUMN_TO_KEY = {"brand": "brand", "color": "color"}

# SQLite caps bound parameters per statement (999 on older builds), so bulk deletes go out in chunks.
SQLITE_PARAM_CHUNK_SIZE = 500

# Ceiling for the edit-distance fallback below; beyond 2 edits the "correction" is a different word.
MAX_EDIT_DISTANCE_FALLBACK = 2
MAX_CORRECTION_WORD_LENGTH = 40
MAX_TRIGRAM_CANDIDATES = 100

SEARCH_CLASS_PATH = "commera.search.sqlite_product_search.SqliteProductSearch"
CORE_BUILD_INDEX = "frappe.search.sqlite_search.build_index"
BUILD_TIMEOUT = 2 * 60 * 60 + 10 * 60
# A build's batches price from cached lists; its refresh replaces them, as does any stamped write.
BUILD_PRICE_SEQ = 0

ARABIC_SCRIPT_LANGUAGES = {"ar", "fa", "ur"}
# Sorts after every character, so `word < prefix + LAST_CHARACTER` bounds a prefix range.
LAST_CHARACTER = "\U0010ffff"

REQUIRED_INDEX_TABLES = frozenset(
	{
		"search_fts",
		"product_detail",
		"search_language",
		"search_price",
		"search_price_stamp",
		"search_collection",
		"search_price_market",
	}
)

# Worker-level stat-validated cache of index shape, markets, and languages: db_path -> (file_sig, meta).
_SQLITE_META_CACHE: dict[str, tuple[tuple, dict]] = {}


def _file_signature(db_path: str) -> tuple | None:
	"""Stat signature covering the DB file and any non-empty WAL so rebuilds/writes invalidate instantly."""
	try:
		st = os.stat(db_path)
	except OSError:
		return None
	wal_sig = None
	try:
		wst = os.stat(f"{db_path}-wal")
		if wst.st_size > 0:
			wal_sig = (wst.st_ino, wst.st_mtime_ns, wst.st_size)
	except OSError:
		pass
	return (st.st_ino, st.st_mtime_ns, st.st_size, wal_sig)


def clear_sqlite_meta_cache(*_args, **_kwargs) -> None:
	_SQLITE_META_CACHE.clear()


class SqliteProductSearch(SQLiteSearch, SearchEngineBase):
	INDEX_NAME = "commera_product_search.db"

	INDEX_SCHEMA: ClassVar = {
		"text_fields": ["title", "content"],
		# `market` is "" on a record's own row. A market row swaps its title for that market's titles.
		# Prices live in search_price, one row per product and market.
		"metadata_fields": ["item_group", "brand", "color", "route_slug", "market"],
		"tokenizer": "unicode61 remove_diacritics 2",
	}

	PRODUCT_DETAIL_COLUMNS: ClassVar = ("doc_id", *CARD_COLUMNS)

	INDEXABLE_DOCTYPES: ClassVar = {
		"Style Attribute Variant": {
			"fields": [
				"name",
				{"title": "display_name"},
				{"content": "display_name"},
				"item_group",
			],
			"filters": {"is_published": 1},
		},
		"Commera Collection": {
			"fields": [
				"name",
				{"title": "title"},
				{"content": "title"},
			],
			"filters": {"enabled": 1},
		},
	}

	RECORD_BUILDERS: ClassVar = {
		"Style Attribute Variant": build_product_search_records,
		"Commera Collection": build_category_search_records,
	}

	def get_search_filters(self):
		return {"market": get_search_markets()}

	def can_rank(self, term):
		"""True for a term of at least MIN_QUERY_LENGTH, once the index exists.
		An Arabic term also needs an Arabic language in the index, else frappe.qb serves it."""
		term = (term or "").strip()
		if len(term) < MIN_QUERY_LENGTH or not self.index_exists():
			return False
		if not self.prices_market(get_price_market()):
			return False
		return not is_arabic_query(term) or self.indexes_arabic()

	def prices_market(self, key):
		"""Whether the build priced the market `key`. A newer market waits for the rebuild it enqueued."""
		cached = getattr(self, "price_markets_cache", None)
		if cached is None:
			meta = self._load_index_meta()
			cached = self.price_markets_cache = meta["price_markets"]
		return key in cached

	def indexes_arabic(self):
		"""Whether the index holds a language in Arabic script, memoized like index_exists()."""
		cached = getattr(self, "indexes_arabic_cache", None)
		if cached is None:
			meta = self._load_index_meta()
			cached = self.indexes_arabic_cache = meta["indexes_arabic"]
		return cached

	# -- read-only connection reuse & stat-validated metadata cache -----------------------------

	def _clear_meta_instance_cache(self):
		self.index_exists_cache = None
		self.price_markets_cache = None
		self.indexes_arabic_cache = None

	def close_read_connection(self):
		conn = getattr(self, "_ro_conn", None)
		if conn is not None:
			try:
				conn.close()
			except sqlite3.Error:
				pass
			self._ro_conn = None
			self._ro_conn_sig = None

	def __del__(self):
		self.close_read_connection()

	def _get_read_connection(self):
		sig = _file_signature(self.db_path)
		conn = getattr(self, "_ro_conn", None)
		if conn is not None and getattr(self, "_ro_conn_sig", None) == sig and sig is not None:
			return conn
		self.close_read_connection()
		conn = self._get_connection(read_only=True)
		self._ro_conn = conn
		self._ro_conn_sig = sig
		return conn

	def sql(self, query, params=None, read_only=False, commit=False):
		if read_only and not commit:
			conn = self._get_read_connection()
			try:
				cursor = conn.cursor()
				cursor.execute(query, params or [])
				return cursor.fetchall()
			except sqlite3.Error:
				# Retry once if the index file was replaced mid-request.
				if _file_signature(self.db_path) != getattr(self, "_ro_conn_sig", None):
					self.close_read_connection()
					conn = self._get_read_connection()
					cursor = conn.cursor()
					cursor.execute(query, params or [])
					return cursor.fetchall()
				raise
		self.close_read_connection()
		_SQLITE_META_CACHE.pop(self.db_path, None)
		self._clear_meta_instance_cache()
		return super().sql(query, params=params, read_only=read_only, commit=commit)

	def _with_connection(self, callback, read_only=False):
		if read_only:
			conn = self._get_read_connection()
			return callback(conn.cursor())
		self.close_read_connection()
		_SQLITE_META_CACHE.pop(self.db_path, None)
		self._clear_meta_instance_cache()
		return super()._with_connection(callback, read_only=False)

	def drop_index(self):
		self.close_read_connection()
		_SQLITE_META_CACHE.pop(self.db_path, None)
		self._clear_meta_instance_cache()
		return super().drop_index()

	def _load_index_meta(self) -> dict:
		sig = _file_signature(self.db_path)
		if sig is None:
			return {"index_exists": False, "price_markets": frozenset(), "indexes_arabic": False}
		cached = _SQLITE_META_CACHE.get(self.db_path)
		if cached is not None and cached[0] == sig:
			return cached[1]
		meta = self._inspect_index_meta()
		if len(_SQLITE_META_CACHE) > 64:
			_SQLITE_META_CACHE.clear()
		_SQLITE_META_CACHE[self.db_path] = (sig, meta)
		return meta

	def _inspect_index_meta(self) -> dict:
		try:
			tables = {
				row["name"]
				for row in self.sql("SELECT name FROM sqlite_master WHERE type='table'", read_only=True)
			}
			valid = (
				REQUIRED_INDEX_TABLES.issubset(tables)
				and self.has_columns("search_price_market", ("seq",))
				and self.has_columns("search_fts", ("market",))
			)
			if not valid:
				return {"index_exists": False, "price_markets": frozenset(), "indexes_arabic": False}
			market_rows = self.sql("SELECT market FROM search_price_market", read_only=True)
			lang_rows = self.sql("SELECT code FROM search_language", read_only=True)
			return {
				"index_exists": True,
				"price_markets": frozenset(row["market"] for row in market_rows),
				"indexes_arabic": any(
					row["code"].split("-")[0].lower() in ARABIC_SCRIPT_LANGUAGES for row in lang_rows
				),
			}
		except sqlite3.Error:
			return {"index_exists": False, "price_markets": frozenset(), "indexes_arabic": False}

	# -- index shape ----------------------------------------------------------------------------

	def index_exists(self):
		"""Whether a current-shape index is present, memoized for this instance."""
		# Read paths share one request-scoped instance; write/build paths use fresh ones, so it never goes stale.
		cached = getattr(self, "index_exists_cache", None)
		if cached is None:
			cached = self.index_exists_cache = self._load_index_meta()["index_exists"]
		return cached

	def has_columns(self, table, columns):
		try:
			rows = self.sql(f"PRAGMA table_info({table})", read_only=True)
		except sqlite3.Error:
			return False
		existing = {row["name"] for row in rows}
		return all(column in existing for column in columns)

	def _ensure_fts_table(self):
		super()._ensure_fts_table()
		self._with_connection(self.create_sibling_tables)

	def create_sibling_tables(self, cursor):
		cursor.execute("CREATE TABLE IF NOT EXISTS search_size (doc_id TEXT, size TEXT, item_code TEXT)")
		cursor.execute("CREATE INDEX IF NOT EXISTS idx_search_size_doc ON search_size(doc_id)")
		# A product sits in several collections, so membership is a table, not an FTS column.
		cursor.execute("CREATE TABLE IF NOT EXISTS search_collection (doc_id TEXT, item_group TEXT)")
		cursor.execute("CREATE INDEX IF NOT EXISTS idx_search_collection_doc ON search_collection(doc_id)")
		cursor.execute(
			"CREATE INDEX IF NOT EXISTS idx_search_collection_group ON search_collection(item_group)"
		)

		# The published languages whose titles this build indexed.
		cursor.execute("CREATE TABLE IF NOT EXISTS search_language (code TEXT PRIMARY KEY)")
		cursor.execute("DELETE FROM search_language")
		codes = [(language.code,) for language in StorefrontLanguages.load().published]
		cursor.executemany("INSERT INTO search_language (code) VALUES (?)", codes)
		# The languages and prices the build started with. A resumed build restarts when they changed.
		cursor.execute("CREATE TABLE IF NOT EXISTS search_generation (generation TEXT)")
		cursor.execute("DELETE FROM search_generation")
		generation = getattr(self, "build_generation", None) or index_generation()
		cursor.execute("INSERT INTO search_generation (generation) VALUES (?)", (generation,))

		self.create_price_tables(cursor)

		columns = ",\n".join(self.product_detail_column_defs())
		cursor.execute(f"CREATE TABLE IF NOT EXISTS product_detail ({columns})")
		for column in (
			"modified",
			"display_name",
			"item_group",
			"brand",
			"color",
		):
			cursor.execute(f"CREATE INDEX IF NOT EXISTS idx_pd_{column} ON product_detail({column})")

	def create_price_tables(self, cursor):
		cursor.execute(
			"CREATE TABLE IF NOT EXISTS search_price (doc_id TEXT, market TEXT, effective_price REAL, "
			"sale_price REAL, default_price REAL, discount_percent REAL, has_discount INTEGER, "
			"sale_end_date TEXT, PRIMARY KEY (market, doc_id))"
		)
		cursor.execute("CREATE INDEX IF NOT EXISTS idx_search_price_doc ON search_price(doc_id)")
		# The price sequence each product's rows were read at (price_seq). Kept when its rows go.
		cursor.execute(
			"CREATE TABLE IF NOT EXISTS search_price_stamp (doc_id TEXT PRIMARY KEY, seq INTEGER NOT NULL)"
		)
		# The markets this build prices. A search in any other market is served by frappe.qb.
		cursor.execute(
			"CREATE TABLE IF NOT EXISTS search_price_market (market TEXT PRIMARY KEY, seq INTEGER NOT NULL)"
		)
		self.write_price_markets(cursor, BUILD_PRICE_SEQ, get_price_markets())

	def max_price_seq(self) -> int:
		"""The highest price stamp in the live index or a build in progress, or 0 without one."""
		paths = (self.db_path, self._get_db_path(is_temp=True))
		return max(stored_max_seq(path) for path in paths)

	def write_price_markets(self, cursor, seq, price_markets):
		"""Replace the priced markets, unless a writer that read a newer sequence replaced them."""
		stored = cursor.execute("SELECT MAX(seq) FROM search_price_market").fetchone()[0]
		if stored is not None and stored > seq:
			return
		cursor.execute("DELETE FROM search_price_market")
		cursor.executemany(
			"INSERT INTO search_price_market (market, seq) VALUES (?, ?)",
			[(key, seq) for key in price_markets],
		)

	def product_detail_column_defs(self):
		integer_columns = {"is_stock_item", "has_discount"}
		real_columns = {"default_price", "sale_price", "effective_price", "discount_percent"}
		definitions = []
		for column in self.PRODUCT_DETAIL_COLUMNS:
			if column == "doc_id":
				definitions.append("doc_id TEXT PRIMARY KEY")
			elif column in real_columns:
				definitions.append(f"{column} REAL")
			elif column in integer_columns:
				definitions.append(f"{column} INTEGER")
			else:
				definitions.append(f"{column} TEXT")
		return definitions

	# -- builds ---------------------------------------------------------------------------------

	def build_index(self, batch_size=1000, is_continuation=False):
		self.build_generation = generation = index_generation()
		if is_continuation and self.stored_generation() != generation:
			# The finished batches hold the old languages' titles or the old prices.
			self.discard_partial_build()
			is_continuation = False
		super().build_index(batch_size=batch_size, is_continuation=is_continuation)
		# The batches read their prices before later price writes: the refresh supersedes them.
		self.refresh_prices()
		rebuild_if_generation_changes(self, generation, SEARCH_CLASS_PATH)

	def refresh_prices(self):
		"""Rewrite every product's prices and the priced markets from a fresh read. Raises on failure,
		so the build fails and a retry reconciles. Rows a newer read stamped stay (price_seq)."""
		self.index_exists_cache = None
		if not self.index_exists():
			return
		read = price_seq.PriceRead.begin()
		products = frappe.qb.get_query(PRODUCT_DOCTYPE, filters=self.product_filters(), fields=["name"])
		prices = {
			f"{PRODUCT_DOCTYPE}:{name}": by_market
			for name, by_market in all_card_prices(products, read.price_markets).items()
		}

		def replace_prices(cursor):
			# A product this read did not find loses its rows.
			for (doc_id,) in cursor.execute(
				"SELECT doc_id FROM search_price UNION SELECT doc_id FROM search_price_stamp"
			).fetchall():
				prices.setdefault(doc_id, {})
			self.write_stamped_prices(cursor, read.seq, prices)
			self.write_price_markets(cursor, read.seq, read.price_markets)

		self.write_transaction(replace_prices)

	def product_filters(self):
		return self.INDEXABLE_DOCTYPES[PRODUCT_DOCTYPE]["filters"]

	def stored_generation(self):
		"""The index generation the build being resumed started with, or None."""
		temp_path = self._get_db_path(is_temp=True)
		path = temp_path if os.path.exists(temp_path) else self.db_path
		if not os.path.exists(path):
			return None
		try:
			with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as connection:
				row = connection.execute("SELECT generation FROM search_generation").fetchone()
		except sqlite3.Error:
			return None
		return row[0] if row else None

	def discard_partial_build(self):
		temp_path = self._get_db_path(is_temp=True)
		if os.path.exists(temp_path):
			os.unlink(temp_path)

	def enqueue_full_rebuild(self, deduplicate=False):
		"""Enqueue a full rebuild on the long queue. Returns the enqueue payload."""
		# Core builds into a temp DB and renames it over the live one, so the index keeps serving.
		return frappe.enqueue(
			CORE_BUILD_INDEX,
			queue="long",
			enqueue_after_commit=True,
			timeout=BUILD_TIMEOUT,
			job_id=SEARCH_CLASS_PATH if deduplicate else None,
			deduplicate=deduplicate,
			search_class_path=SEARCH_CLASS_PATH,
			force=True,
		)

	def ensure_index_built(self):
		"""Build the index when it is absent, or resume a build that died part-way through."""
		# No sqlite_search hook here, so core's own resume never sees this index; a leftover temp DB is
		# the only trace of an interrupted build.
		is_continuation = os.path.exists(self._get_db_path(is_temp=True))
		if self.index_exists() and not is_continuation:
			return None
		if not frappe.db.exists("Style Attribute Variant", {"is_published": 1}):
			return None
		return frappe.enqueue(
			CORE_BUILD_INDEX,
			queue="long",
			enqueue_after_commit=True,
			timeout=BUILD_TIMEOUT,
			job_id=f"{SEARCH_CLASS_PATH}_continuation" if is_continuation else SEARCH_CLASS_PATH,
			deduplicate=True,
			search_class_path=SEARCH_CLASS_PATH,
			force=is_continuation,
			is_continuation=is_continuation,
		)

	# -- record overlay -------------------------------------------------------------------------

	def build_records_for(self, doctype, names, price_markets=None):
		builder = self.RECORD_BUILDERS.get(doctype)
		if not builder:
			return {}
		records = builder(names, price_markets) if doctype == PRODUCT_DOCTYPE else builder(names)
		return {record["name"]: record for record in records}

	def overlay_records(self, docs, records):
		for doc in docs:
			record = records.get(doc.name)
			if not record:
				doc.search_content = ""
				continue
			doc.search_content = record.get("content") or ""
			doc.market_titles = record.get("market_titles") or {}
			doc.brand = record.get("brand") or ""
			doc.color = record.get("color") or ""
			doc.item_group = record.get("item_group") or doc.get("item_group") or ""
			doc.route_slug = record.get("route_slug") or ""
			doc.sizes = record.get("sizes") or []
			doc.collections = record.get("collections") or []
			doc.product_detail = record.get("detail")
			doc.market_prices = record.get("market_prices") or {}

	def get_documents_paginated(
		self, doctype, limit=1000, last_indexed_modified=None, last_indexed_name=None
	):
		docs = super().get_documents_paginated(
			doctype,
			limit=limit,
			last_indexed_modified=last_indexed_modified,
			last_indexed_name=last_indexed_name,
		)
		if not docs:
			return docs
		records = self.build_records_for(doctype, [doc.name for doc in docs])
		self.overlay_records(docs, records)
		return docs

	def prepare_document(self, doc):
		document = super().prepare_document(doc)
		if document:
			content = getattr(doc, "search_content", document.get("content", ""))
			document["content"] = searchable_content(document.get("title"), content)
			document["market"] = SHOP_WIDE
			document["_own_content"] = content
			document["_market_titles"] = getattr(doc, "market_titles", None) or {}
			document["_sizes"] = getattr(doc, "sizes", None) or []
			document["_collections"] = getattr(doc, "collections", None) or []
			document["_detail"] = getattr(doc, "product_detail", None)
			document["_market_prices"] = getattr(doc, "market_prices", None) or {}
		return document

	# -- incremental writes ---------------------------------------------------------------------

	def index_doc(self, doctype, docname):
		"""Rebuild and write one doc's index rows directly."""
		# Not core's queue path: it re-reads the doc without the record overlay and wipes product_detail rows.
		self.index_docs(doctype, [docname])

	def index_docs(self, doctype, names):
		"""Re-sync many docs at once: one batched record build, one FTS write, one delete pass."""
		self.raise_if_not_indexed()
		names = list(names)
		if not names:
			return

		read = price_seq.PriceRead.begin()
		records = self.build_records_for(doctype, names, read.price_markets)
		self._index_documents(self.documents_for(doctype, names, records), seq=read.seq)
		self.remove_docs(doctype, [name for name in names if name not in records], seq=read.seq)

	def documents_for(self, doctype, names, records):
		"""Indexable documents for the names that produced a record, overlaid with their record data."""
		config = self.doc_configs[doctype]
		docs = []
		for name in names:
			record = records.get(name)
			if not record:
				continue
			doc = frappe._dict(doctype=doctype, name=name)
			doc[config["title_field"]] = record["title"]
			doc[config["content_field"]] = record["title"]
			docs.append(doc)

		self.overlay_records(docs, records)
		return [document for document in (self.prepare_document(doc) for doc in docs) if document]

	def _index_documents(self, documents, seq=BUILD_PRICE_SEQ):
		"""`seq`: the price sequence the caller read before its prices (price_seq.PriceRead)."""
		super()._index_documents(documents)

		def index_siblings(cursor):
			prices = {}
			for document in documents:
				doc_id = document.get("id")
				if not doc_id:
					continue
				self.write_search_size(cursor, doc_id, document.get("_sizes") or [])
				self.write_search_collection(cursor, doc_id, document.get("_collections") or [])
				self.write_product_detail(cursor, doc_id, document.get("_detail"))
				if document.get("doctype") == PRODUCT_DOCTYPE:
					prices[doc_id] = document.get("_market_prices") or {}
			self.write_stamped_prices(cursor, seq, prices)
			self.write_market_rows(cursor, documents)

		self.write_transaction(index_siblings)

	def write_transaction(self, write):
		"""Run write(cursor) in one SQLite transaction that holds the write lock from its first read."""

		def run(cursor):
			cursor.execute("BEGIN IMMEDIATE")
			write(cursor)

		self._with_connection(run)

	def write_market_rows(self, cursor, documents):
		"""A row per market title of each document. Core's write deleted the old ones with its doc_id."""
		fields = ["doc_id", *self.schema["text_fields"], *self.schema["metadata_fields"]]
		rows = [
			tuple(strip_surrogates(row.get(field, "")) for field in fields)
			for document in documents
			for row in market_rows(document)
		]
		if not rows:
			return
		placeholders = ", ".join("?" for _ in fields)
		insert_sql = f"INSERT INTO search_fts ({', '.join(fields)}) VALUES ({placeholders})"
		# Core deletes a document's rows through its row map, so an unmapped row outlives every reindex.
		# Frappe v16 has no row map.
		if hasattr(self, "_insert_rows"):
			self._insert_rows(cursor, insert_sql, rows)
		else:
			cursor.executemany(insert_sql, rows)

	def write_search_size(self, cursor, doc_id, sizes):
		cursor.execute("DELETE FROM search_size WHERE doc_id = ?", (doc_id,))
		rows = [(doc_id, size.get("size") or "", size.get("item_code") or "") for size in sizes]
		if rows:
			cursor.executemany("INSERT INTO search_size (doc_id, size, item_code) VALUES (?, ?, ?)", rows)

	def write_stamped_prices(self, cursor, seq, prices_by_doc):
		"""Replace the rows of each doc in {doc_id: {market: prices}} and stamp it `seq`. A doc stamped
		higher keeps its rows: that writer read the database later. Run it in write_transaction()."""
		newer = {
			doc_id
			for (doc_id,) in cursor.execute(
				"SELECT doc_id FROM search_price_stamp WHERE seq > ?", (seq,)
			).fetchall()
		}
		doc_ids = [doc_id for doc_id in prices_by_doc if doc_id not in newer]
		for chunk in create_batch(doc_ids, SQLITE_PARAM_CHUNK_SIZE):
			placeholders = ", ".join("?" for _ in chunk)
			cursor.execute(f"DELETE FROM search_price WHERE doc_id IN ({placeholders})", chunk)
		rows = [
			(doc_id, market, *(prices.get(column) for column in PRICE_COLUMNS))
			for doc_id in doc_ids
			for market, prices in prices_by_doc[doc_id].items()
		]
		self.insert_price_rows(cursor, rows)
		cursor.executemany(
			"INSERT OR REPLACE INTO search_price_stamp (doc_id, seq) VALUES (?, ?)",
			[(doc_id, seq) for doc_id in doc_ids],
		)

	def insert_price_rows(self, cursor, rows):
		columns = ("doc_id", "market", *PRICE_COLUMNS)
		if rows:
			placeholders = ", ".join("?" for _ in columns)
			cursor.executemany(
				f"INSERT INTO search_price ({', '.join(columns)}) VALUES ({placeholders})", rows
			)

	def write_search_collection(self, cursor, doc_id, collections):
		cursor.execute("DELETE FROM search_collection WHERE doc_id = ?", (doc_id,))
		rows = [(doc_id, collection) for collection in collections]
		if rows:
			cursor.executemany("INSERT INTO search_collection (doc_id, item_group) VALUES (?, ?)", rows)

	def write_product_detail(self, cursor, doc_id, detail):
		cursor.execute("DELETE FROM product_detail WHERE doc_id = ?", (doc_id,))
		if not detail:
			return
		row = {**detail, "doc_id": doc_id}
		columns = self.PRODUCT_DETAIL_COLUMNS
		placeholders = ", ".join("?" for _ in columns)
		values = tuple(row.get(column) for column in columns)
		cursor.execute(
			f"INSERT INTO product_detail ({', '.join(columns)}) VALUES ({placeholders})",
			values,
		)

	def remove_documents_deleted_during_build(self, doctype, started_at):
		"""Core drops each name it finds in Deleted Document; a product recreated during the build stays."""
		deleted = frappe.get_all(
			"Deleted Document",
			filters={"deleted_doctype": doctype, "creation": (">=", started_at)},
			pluck="deleted_name",
		)
		self.index_docs(doctype, sorted(set(deleted)))

	def remove_doc(self, doctype, docname):
		"""Drop the doc whatever the database holds. The sync jobs reconcile through index_docs instead."""
		super().remove_doc(doctype, docname)
		self.remove_docs(doctype, [docname], price_seq.read_price_seq())

	def remove_docs(self, doctype, names, seq):
		"""Drop many docs from the FTS table and its sibling tables. `seq` stamps their price removal."""
		self.raise_if_not_indexed()
		names = list(names)
		if not names:
			return
		for chunk in create_batch(names, SQLITE_PARAM_CHUNK_SIZE):
			doc_ids = tuple(f"{doctype}:{name}" for name in chunk)
			placeholders = ", ".join("?" for _ in doc_ids)
			for table in ("search_fts", "search_size", "search_collection", "product_detail"):
				self.sql(f"DELETE FROM {table} WHERE doc_id IN ({placeholders})", doc_ids, commit=True)
		self.remove_prices(doctype, [f"{doctype}:{name}" for name in names], seq)

	def remove_prices(self, doctype, doc_ids, seq):
		"""Drop the price rows of `doc_ids` and keep their stamps: an older read cannot add them back."""
		if doctype == PRODUCT_DOCTYPE:
			prices = {doc_id: {} for doc_id in doc_ids}
			self.write_transaction(lambda cursor: self.write_stamped_prices(cursor, seq, prices))

	# -- card hydration -------------------------------------------------------------------------

	def hydrate_cards(self, names):
		"""Card dicts for the given variant names, in `names` order, from product_detail + search_size."""
		if not names:
			return []

		card_by_name = {}
		sizes_by_name = {}
		prices_by_name = {}
		market = get_price_market()
		# Chunked: SQLite caps bound parameters per statement, and nothing bounds the caller's name list.
		for chunk in create_batch(list(names), SQLITE_PARAM_CHUNK_SIZE):
			doc_ids = tuple(f"Style Attribute Variant:{name}" for name in chunk)
			placeholders = ", ".join("?" for _ in doc_ids)

			for row in self.sql(
				f"SELECT * FROM product_detail WHERE doc_id IN ({placeholders})",
				doc_ids,
				read_only=True,
			):
				card_by_name[row["name"]] = {key: row[key] for key in row.keys() if key != "doc_id"}

			for row in self.sql(
				f"SELECT doc_id, size, item_code FROM search_size WHERE doc_id IN ({placeholders})",
				doc_ids,
				read_only=True,
			):
				name = row["doc_id"].split(":", 1)[1]
				sizes_by_name.setdefault(name, []).append(
					{"size": row["size"], "item_code": row["item_code"]}
				)

			for row in self.sql(
				f"SELECT * FROM search_price WHERE market = ? AND doc_id IN ({placeholders})",
				(market, *doc_ids),
				read_only=True,
			):
				name = row["doc_id"].split(":", 1)[1]
				prices_by_name[name] = {column: row[column] for column in PRICE_COLUMNS}

		cards = []
		for name in names:
			card = card_by_name.get(name)
			if not card:
				continue
			card["sizes"] = sizes_by_name.get(name, [])
			# product_detail holds the store prices; a product its market cannot price has none.
			card.update(prices_by_name.get(name) or dict.fromkeys(PRICE_COLUMNS))
			cards.append(card)
		return cards

	# -- facets ---------------------------------------------------------------------------------

	NARROW_KEY_TO_COLUMN: ClassVar = {
		"brands": "brand",
		"colors": "color",
	}

	COLUMN_TO_NARROW_KEY: ClassVar = {column: key for key, column in NARROW_KEY_TO_COLUMN.items()}

	def count_facets(self, fts_query, filters=None):
		"""Sidebar counts per facet, each narrowed by every OTHER selected filter but not by its own."""
		# Must match the frappe.qb sidebar: www/products/list.py pops the facet's own key before querying.
		selected = filters or {}
		has_facet_filter = any(
			selected.get(k) for k in ("brands", "colors", "sizes", "subcategory_collections")
		)
		if not has_facet_filter:
			return self._count_facets_unfiltered(fts_query, selected)
		counts = {}
		for column, key in FACET_COLUMN_TO_KEY.items():
			narrow_sql, narrow_params = self.narrow_clause(selected, self.COLUMN_TO_NARROW_KEY[column])
			rows = self.sql(
				f"SELECT {column} AS value, COUNT(DISTINCT doc_id) AS count FROM search_fts "
				f"WHERE search_fts MATCH ? AND {column} IS NOT NULL AND {column} != ''{narrow_sql} "
				f"GROUP BY {column} ORDER BY count DESC",
				(fts_query, *narrow_params),
				read_only=True,
			)
			counts[key] = {row["value"]: row["count"] for row in rows}
		counts["size"] = self.size_facet_counts(fts_query, selected)
		counts["category"] = self.collection_facet_counts(fts_query, selected)
		return counts

	def _count_facets_unfiltered(self, fts_query, selected):
		"""Single FTS scan for brand/color + doc_id list when no facet filter narrows the others."""
		narrow_sql, narrow_params = self.narrow_clause(selected, None)
		rows = self.sql(
			f"SELECT DISTINCT doc_id, brand, color FROM search_fts WHERE search_fts MATCH ?{narrow_sql}",
			(fts_query, *narrow_params),
			read_only=True,
		)
		if not rows:
			return {"brand": {}, "color": {}, "size": {}, "category": {}}
		brand_docs: dict[str, set[str]] = {}
		color_docs: dict[str, set[str]] = {}
		doc_ids: set[str] = set()
		for row in rows:
			doc_id = row["doc_id"]
			doc_ids.add(doc_id)
			if brand := row["brand"]:
				brand_docs.setdefault(brand, set()).add(doc_id)
			if color := row["color"]:
				color_docs.setdefault(color, set()).add(doc_id)
		counts = {
			"brand": {k: len(v) for k, v in sorted(brand_docs.items(), key=lambda item: -len(item[1]))},
			"color": {k: len(v) for k, v in sorted(color_docs.items(), key=lambda item: -len(item[1]))},
		}
		if len(doc_ids) <= SQLITE_PARAM_CHUNK_SIZE:
			id_tuple = tuple(doc_ids)
			placeholders = ", ".join("?" for _ in id_tuple)
			size_rows = self.sql(
				f"SELECT size, COUNT(DISTINCT doc_id) AS count FROM search_size "
				f"WHERE size != '' AND doc_id IN ({placeholders}) "
				"GROUP BY size ORDER BY CAST(size AS REAL), size",
				id_tuple,
				read_only=True,
			)
			cat_rows = self.sql(
				f"SELECT item_group, COUNT(DISTINCT doc_id) AS count FROM search_collection "
				f"WHERE doc_id IN ({placeholders}) GROUP BY item_group ORDER BY count DESC",
				id_tuple,
				read_only=True,
			)
			counts["size"] = {row["size"]: row["count"] for row in size_rows}
			counts["category"] = {row["item_group"]: row["count"] for row in cat_rows}
		else:
			counts["size"] = self.size_facet_counts(fts_query, selected)
			counts["category"] = self.collection_facet_counts(fts_query, selected)
		return counts

	def collection_facet_counts(self, fts_query, filters=None):
		"""Products per collection; a product in two collections counts in both."""
		narrow_sql, narrow_params = self.narrow_clause(filters or {}, "subcategory_collections")
		rows = self.sql(
			"SELECT item_group, COUNT(DISTINCT doc_id) AS count FROM search_collection WHERE doc_id IN "
			f"(SELECT doc_id FROM search_fts WHERE search_fts MATCH ?{narrow_sql}) "
			"GROUP BY item_group ORDER BY count DESC",
			(fts_query, *narrow_params),
			read_only=True,
		)
		return {row["item_group"]: row["count"] for row in rows}

	def size_facet_counts(self, fts_query, filters=None):
		narrow_sql, narrow_params = self.narrow_clause(filters or {}, "sizes")
		rows = self.sql(
			"SELECT size, COUNT(DISTINCT doc_id) AS count FROM search_size "
			"WHERE size != '' AND doc_id IN "
			f"(SELECT doc_id FROM search_fts WHERE search_fts MATCH ?{narrow_sql}) "
			# Sizes sort numerically to match the frappe.qb sidebar's Cast_(size, "Decimal"); label breaks ties.
			"GROUP BY size ORDER BY CAST(size AS REAL), size",
			(fts_query, *narrow_params),
			read_only=True,
		)
		return {row["size"]: row["count"] for row in rows}

	def narrow_clause(self, selected, drop_key, prefix=""):
		markets = get_search_markets()
		clauses = [f" AND {prefix}market IN ({', '.join('?' for _ in markets)})"]
		params = list(markets)
		for narrow_key, column in self.NARROW_KEY_TO_COLUMN.items():
			if narrow_key == drop_key:
				continue
			values = selected.get(narrow_key)
			if not values:
				continue
			placeholders = ", ".join("?" for _ in values)
			clauses.append(f" AND {prefix}{column} IN ({placeholders})")
			params.extend(values)
		# The ?category= tab scope is not a facet: no facet drops it, so it narrows every count too.
		for key in ("subcategory_collections", "category_collections"):
			if key != drop_key and selected.get(key):
				placeholders = ", ".join("?" for _ in selected[key])
				clauses.append(
					f" AND {prefix}doc_id IN "
					f"(SELECT doc_id FROM search_collection WHERE item_group IN ({placeholders}))"
				)
				params.extend(selected[key])
		if drop_key != "sizes" and selected.get("sizes"):
			placeholders = ", ".join("?" for _ in selected["sizes"])
			clauses.append(
				f" AND {prefix}doc_id IN (SELECT doc_id FROM search_size WHERE size IN ({placeholders}))"
			)
			params.extend(selected["sizes"])
		price_sql, price_params = self.price_clause(selected, prefix)
		clauses.append(price_sql)
		params.extend(price_params)
		return "".join(clauses), params

	def price_clause(self, filters, prefix=""):
		"""Products priced in the request's market, within the min_price/max_price/has_discount filters.
		Menu entries have no price, so they always pass."""
		conditions = ["market = ?"]
		params = [get_price_market()]
		# flt() the bounds: a query string may send "" or text.
		if min_price := flt(filters.get("min_price")):
			conditions.append("effective_price >= ?")
			params.append(min_price)
		if max_price := flt(filters.get("max_price")):
			conditions.append("effective_price <= ?")
			params.append(max_price)
		if filters.get("has_discount"):
			conditions.append("has_discount = 1")
		priced = f"SELECT doc_id FROM search_price WHERE {' AND '.join(conditions)}"
		return f" AND ({prefix}doctype = ? OR {prefix}doc_id IN ({priced}))", [CATEGORY_DOCTYPE, *params]

	# -- search grid ----------------------------------------------------------------------------

	def detail_order(self, sort_by):
		"""ORDER BY fragment over the product and its market prices; `name` breaks ties so pages never overlap."""
		columns = {
			"price_low": "search_price.effective_price ASC",
			"price_high": "search_price.effective_price DESC",
			"name": "product_detail.display_name ASC",
			"new_arrival": "product_detail.modified DESC",
			"discount": "search_price.discount_percent DESC",
		}
		primary = columns.get(sort_by)
		return f"{primary}, product_detail.name ASC" if primary else "product_detail.name ASC"

	def _prepare_fts_query(self, query):
		"""Core's FTS5 query, where an Arabic word matches any of its forms."""
		# A NUL inside a quoted term makes SQLite report an unterminated string.
		query = query.replace("\x00", "")
		if not is_arabic_query(query):
			return super()._prepare_fts_query(query)
		# FTS5 rejects an implicit AND next to a bracketed group, so AND is explicit.
		return " AND ".join(self.fts_term(word) for word in query.split())

	def fts_term(self, word):
		phrases = [fts_phrase(form) for form in arabic_word_forms(word)]
		return phrases[0] if len(phrases) == 1 else f"({' OR '.join(phrases)})"

	def fts_query_for(self, term):
		"""Expanded + escaped FTS5 MATCH string for a term, or "" when too short / index missing."""
		term = bound_search_query(term)
		if is_query_too_short(term) or not self.index_exists():
			return ""
		expanded_query, _corrections = self._expand_query_with_corrections(term)
		return self._prepare_fts_query(expanded_query)

	def search_products(self, filters, page=1, page_length=30, sort_by="default"):
		"""Variant names for a text search page: FTS-matched, filtered, sorted, paginated."""
		fts_query = self.fts_query_for((filters.get("search") or "").strip())
		if not fts_query:
			return []
		where, params = self.narrow_clause(filters, None, prefix="search_fts.")
		# A product can match through its own row and its market's. The hidden `rank` is bm25, and
		# unlike bm25() it may be aggregated.
		order = "MIN(search_fts.rank), product_detail.name ASC"
		if sort_by != "default":
			order = self.detail_order(sort_by)
		offset = (page - 1) * page_length
		rows = self.sql(
			"SELECT product_detail.name AS name FROM search_fts "
			"JOIN product_detail ON product_detail.doc_id = search_fts.doc_id "
			"JOIN search_price ON search_price.doc_id = search_fts.doc_id AND search_price.market = ? "
			f"WHERE search_fts MATCH ?{where} GROUP BY product_detail.name "
			f"ORDER BY {order} LIMIT ? OFFSET ?",
			(get_price_market(), fts_query, *params, page_length, offset),
			read_only=True,
		)
		return [row["name"] for row in rows]

	def search_count(self, filters):
		"""Total variants matching a text search + its filters (true count, not capped — count parity)."""
		fts_query = self.fts_query_for((filters.get("search") or "").strip())
		if not fts_query:
			return 0
		where, params = self.narrow_clause(filters, None, prefix="search_fts.")
		rows = self.sql(
			"SELECT COUNT(DISTINCT product_detail.name) AS count FROM search_fts "
			"JOIN product_detail ON product_detail.doc_id = search_fts.doc_id "
			f"WHERE search_fts MATCH ?{where}",
			(fts_query, *params),
			read_only=True,
		)
		return rows[0]["count"] if rows else 0

	def typeahead(self, query, limit=6):
		query = bound_search_query(query)
		if is_query_too_short(query) or not self.index_exists():
			return empty_typeahead()

		expanded_query, corrections = self._expand_query_with_corrections(query)
		hits = self.best_hits(self._prepare_fts_query(expanded_query))
		categories = [hit for hit in hits if hit["doctype"] == CATEGORY_DOCTYPE]
		products = [hit for hit in hits if hit["doctype"] != CATEGORY_DOCTYPE]
		return {
			"product_names": self.ranked_names(products, query)[:limit],
			"category_names": self.ranked_names(categories, query)[:limit],
			"corrected_words": {
				original: suggestion
				for original, suggestion in (corrections or {}).items()
				if original.lower() != suggestion.lower()
			},
		}

	def best_hits(self, fts_query):
		"""Each matching record once, as its best-ranked row, before any limit applies."""
		where, params = self.narrow_clause({}, None)
		columns = ", ".join(self.schema["metadata_fields"])
		try:
			# Bare columns come from the MIN(rank) row. The hidden `rank` is bm25.
			return self.sql(
				f"SELECT doc_id, title AS original_title, {columns}, MIN(rank) AS bm25_score "
				f"FROM search_fts WHERE search_fts MATCH ?{where} GROUP BY doc_id "
				"ORDER BY bm25_score LIMIT ?",
				(fts_query, *params, MAX_RERANK_CANDIDATES),
				read_only=True,
			)
		except sqlite3.Error as error:
			frappe.log_error(f"Search query failed: {error}")
			return []

	def ranked_names(self, hits, query):
		"""Names in core's rerank order. Typeahead ranks each doctype apart, so none crowds out another."""
		return [hit["name"] for hit in self._process_search_results(hits, query)]

	def get_scoring_pipeline(self):
		"""Cache scoring pipeline discovery on the engine instance instead of calling dir()/getattr() per hit."""
		pipeline = getattr(self, "_cached_scoring_pipeline", None)
		if pipeline is None:
			pipeline = super().get_scoring_pipeline()
			self._cached_scoring_pipeline = pipeline
		return pipeline

	def facet_counts(self, filters):
		fts_query = self.fts_query_for((filters.get("search") or "").strip())
		if not fts_query:
			return empty_facets()
		return {**empty_facets(), **self.count_facets(fts_query, filters)}

	# -- spell correction -----------------------------------------------------------------------

	def _expand_query_with_corrections(self, query):
		"""Core's trigram correction plus an edit-distance fallback for short-word typos."""
		# Core's trigram threshold never fires for short terms ("shae"); memoized, one request expands twice.
		cache = getattr(self, "expanded_query_cache", None)
		if cache is None:
			cache = self.expanded_query_cache = {}
		if query not in cache:
			cache[query] = self.expand_query(query)
		return cache[query]

	def expand_query(self, query):
		"""Query with each unknown word swapped for its best vocabulary match, plus the corrections map."""
		expanded_terms = []
		corrections = {}
		resolved = {}

		for typed in bound_search_query(query).split():
			word = arabic_word_forms(typed)[0]
			if len(word) > MAX_CORRECTION_WORD_LENGTH:
				expanded_terms.append(word)
				continue

			if word in resolved:
				replacement = resolved[word]
				expanded_terms.append(replacement)
				if replacement != word and replacement != word.lower():
					corrections[typed] = replacement
				continue

			if self.is_known_word(word):
				resolved[word] = word
				expanded_terms.append(word)
				continue

			candidates = self.fetch_trigram_candidates(word)
			similar_words = self._find_similar_words(word, candidates=candidates)
			if similar_words and similar_words[0] != word:
				resolved[word] = similar_words[0]
				expanded_terms.append(similar_words[0])
				corrections[typed] = similar_words[0]
				continue

			edit_distance_word = self.find_edit_distance_correction(word, candidates=candidates)
			if edit_distance_word and edit_distance_word != word.lower():
				resolved[word] = edit_distance_word
				expanded_terms.append(edit_distance_word)
				corrections[typed] = edit_distance_word
			else:
				resolved[word] = word
				expanded_terms.append(word)

		return " ".join(expanded_terms), corrections if corrections else None

	def _find_similar_words(
		self,
		word,
		max_suggestions=MAX_SPELLING_SUGGESTIONS,
		min_similarity=MIN_SIMILARITY_THRESHOLD,
		*,
		candidates=None,
	):
		"""Find similar words from a bounded trigram candidate set."""
		word = word.lower()
		if len(word) < MIN_WORD_LENGTH or len(word) > MAX_CORRECTION_WORD_LENGTH:
			return []
		word_trigrams = self._generate_trigrams(word)
		if not word_trigrams:
			return []

		if candidates is None:
			candidates = self.fetch_trigram_candidates(word)
		if not candidates:
			return []

		similarities = []
		word_trigram_set = set(word_trigrams)
		word_length = len(word)
		for candidate_word, freq, candidate_length, _shared in candidates:
			if abs(candidate_length - word_length) > MAX_EDIT_DISTANCE:
				continue
			candidate_trigrams = set(self._generate_trigrams(candidate_word))
			union = len(word_trigram_set | candidate_trigrams)
			trigram_similarity = len(word_trigram_set & candidate_trigrams) / union if union > 0 else 0
			if trigram_similarity < 0.3:
				continue
			seq_similarity = difflib.SequenceMatcher(None, word, candidate_word).ratio()
			combined_similarity = (
				trigram_similarity * SIMILARITY_TRIGRAM_WEIGHT + seq_similarity * SIMILARITY_SEQUENCE_WEIGHT
			)
			frequency_boost = min(MAX_FREQUENCY_BOOST, 1.0 + (freq / FREQUENCY_BOOST_FACTOR))
			final_score = combined_similarity * frequency_boost
			if final_score >= min_similarity:
				similarities.append((candidate_word, final_score))

		similarities.sort(key=lambda item: item[1], reverse=True)
		return [candidate for candidate, _score in similarities[:max_suggestions]]

	def is_known_word(self, word):
		"""In the vocabulary. An Arabic word also counts when one of its forms starts a vocabulary word."""
		if not is_arabic_query(word):
			return self.word_in_vocabulary(word)
		# Typeahead sends partial words: "الورد" must stay, not become a correction of "الوردة".
		return any(self.word_in_vocabulary(form, prefix=True) for form in arabic_word_forms(word))

	def word_in_vocabulary(self, word, prefix=False):
		word = word.lower()
		condition, params = "word = ?", (word,)
		if prefix:
			condition, params = "word >= ? AND word < ?", (word, word + LAST_CHARACTER)
		try:
			result = self.sql(
				f"SELECT 1 FROM search_vocabulary WHERE {condition} LIMIT 1", params, read_only=True
			)
			return bool(result)
		except sqlite3.Error:
			return False

	def fetch_trigram_candidates(self, word):
		"""Vocabulary words sharing at least one trigram with `word`, capped by shared trigrams and frequency."""
		word = word.lower()
		if len(word) < MIN_WORD_LENGTH or len(word) > MAX_CORRECTION_WORD_LENGTH:
			return []
		word_trigrams = self._generate_trigrams(word)
		if not word_trigrams:
			return []

		placeholders = ",".join("?" * len(word_trigrams))
		try:
			return self.sql(
				f"""
				SELECT t.word, v.frequency, v.length, COUNT(*) as shared_trigrams
				FROM search_trigrams t
				JOIN search_vocabulary v ON t.word = v.word
				WHERE t.trigram IN ({placeholders})
					AND ABS(v.length - ?) <= ?
				GROUP BY t.word, v.frequency, v.length
				HAVING shared_trigrams >= 1
				ORDER BY shared_trigrams DESC, v.frequency DESC
				LIMIT ?
			""",
				(*word_trigrams, len(word), MAX_EDIT_DISTANCE, MAX_TRIGRAM_CANDIDATES),
				read_only=True,
			)
		except sqlite3.Error:
			return []

	def find_edit_distance_correction(self, word, *, candidates=None):
		"""Best vocabulary correction for a genuine miss, ranked by Levenshtein distance."""
		word = word.lower()
		if len(word) < MIN_WORD_LENGTH or len(word) > MAX_CORRECTION_WORD_LENGTH:
			return None

		if candidates is None:
			candidates = self.fetch_trigram_candidates(word)
		if not candidates:
			return None

		ranked = []
		for candidate_word, frequency, candidate_length, _shared_trigrams in candidates:
			if abs(candidate_length - len(word)) > MAX_EDIT_DISTANCE_FALLBACK:
				continue

			distance = levenshtein_distance(word, candidate_word)
			if distance > MAX_EDIT_DISTANCE_FALLBACK:
				continue

			sequence_ratio = difflib.SequenceMatcher(None, word, candidate_word).ratio()
			ranked.append((distance, -frequency, -sequence_ratio, candidate_word))

		if not ranked:
			return None

		ranked.sort()
		return ranked[0][3]


def stored_max_seq(path: str) -> int:
	"""The highest stamp in the index at `path`, or 0 when it is absent or predates stamps."""
	if not os.path.exists(path):
		return 0
	with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=15)) as connection:
		try:
			row = connection.execute(
				"SELECT MAX(seq) FROM (SELECT seq FROM search_price_stamp "
				"UNION ALL SELECT seq FROM search_price_market)"
			).fetchone()
		except sqlite3.OperationalError as error:
			if "no such" not in str(error):
				raise
			return 0
	return row[0] or 0


def market_rows(document: dict) -> list[dict]:
	"""The record's own row once per market, titled with that market's titles."""
	content = document.get("_own_content") or ""
	return [
		{
			**document,
			"doc_id": document["id"],
			"title": text,
			"content": searchable_content(text, content),
			"market": market,
		}
		for market, text in document.get("_market_titles", {}).items()
	]


def searchable_content(title: str | None, content: str) -> str:
	# The tokenizer has no Arabic rules: also index each Arabic word as a query normalises it.
	forms = arabic_search_forms(f"{title or ''} {content}")
	return f"{content} {forms}".strip()


def fts_phrase(word):
	"""A quoted FTS5 phrase. Long words match as a prefix, as in core."""
	escaped = word.replace('"', '""')
	return f'"{escaped}"*' if len(escaped) > MIN_WORD_LENGTH - 1 else f'"{escaped}"'


def levenshtein_distance(source, target):
	"""Levenshtein edit distance between two strings (iterative two-row DP)."""
	if source == target:
		return 0
	if not source:
		return len(target)
	if not target:
		return len(source)

	previous_row = list(range(len(target) + 1))
	for source_index, source_char in enumerate(source, start=1):
		current_row = [source_index]
		for target_index, target_char in enumerate(target, start=1):
			insert_cost = current_row[target_index - 1] + 1
			delete_cost = previous_row[target_index] + 1
			replace_cost = previous_row[target_index - 1] + (source_char != target_char)
			current_row.append(min(insert_cost, delete_cost, replace_cost))
		previous_row = current_row

	return previous_row[-1]
