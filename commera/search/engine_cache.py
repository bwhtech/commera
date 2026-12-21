"""Picks the active search engine and caches one instance per request for the read paths."""

import frappe

from commera.search.engine import SearchEngineBase
from commera.search.sqlite_product_search import SqliteProductSearch

ENGINES = {"SQLite": SqliteProductSearch}


def get_engine_class(name: str | None = None) -> type[SearchEngineBase]:
	"""The engine class called `name`, or the one chosen in Commera Settings. SQLite is the default."""
	name = name or frappe.get_cached_doc("Commera Settings").get("search_engine")
	return ENGINES.get(name) or SqliteProductSearch


def new_search_engine() -> SearchEngineBase:
	"""A fresh engine for write and build paths, so no memoized read state goes stale."""
	return get_engine_class()()


def get_search_engine() -> SearchEngineBase:
	engine = getattr(frappe.local, "commera_search_engine", None)
	if engine is None:
		engine = new_search_engine()
		frappe.local.commera_search_engine = engine
	return engine


def close_search_engine(*_args, **_kwargs):
	"""Close any open read-only SQLite connection at the end of a request."""
	engine = getattr(frappe.local, "commera_search_engine", None)
	if engine is not None and hasattr(engine, "close_read_connection"):
		engine.close_read_connection()
	frappe.local.commera_search_engine = None


def clear_search_engine():
	"""Drop the request-scoped engine; only tests need it because frappe.local persists across tests."""
	close_search_engine()
