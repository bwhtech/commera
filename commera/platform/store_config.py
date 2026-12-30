"""Zero-dependency leaf for store-wide constants, company/currency lookups, and selling currencies."""

from __future__ import annotations

import frappe

# Ceiling for any IN (...) list this app sends to MariaDB/Postgres.
IN_CLAUSE_CHUNK_SIZE = 1000
# Unicode 17 and 18 signs, newer than the Currency records. public/fonts/currency-signs draws them.
CURRENCY_SIGNS = {"SAR": "\u20c1", "AED": "\u20c3"}
# Plain-text labels that replace a Currency record's symbol on the storefront only.
CURRENCY_TEXT_SYMBOLS = {"KES": "KSh\u00a0"}

SELLING_CURRENCIES_CACHE_KEY = "commera:selling_currencies"
SELLING_CURRENCIES_TTL = 300


def get_store_company() -> str | None:
	return frappe.get_cached_value("Commera Settings", "Commera Settings", "company") or (
		frappe.defaults.get_global_default("company")
	)


def get_store_currency(company: str | None = None) -> str:
	company = company or get_store_company()
	currency = frappe.get_cached_value("Company", company, "default_currency") if company else None
	return currency or frappe.defaults.get_global_default("currency")


def get_selling_currencies() -> set[str]:
	if not _can_use_cache():
		return set(_load_selling_currencies())
	cached = frappe.cache.get_value(SELLING_CURRENCIES_CACHE_KEY)
	if cached is not None:
		return set(cached)
	currencies = _load_selling_currencies()
	frappe.cache.set_value(SELLING_CURRENCIES_CACHE_KEY, currencies, expires_in_sec=SELLING_CURRENCIES_TTL)
	return set(currencies)


def clear_selling_currencies_cache(*_args, **_kwargs) -> None:
	frappe.cache.delete_value(SELLING_CURRENCIES_CACHE_KEY)
	if not getattr(frappe.local, "db", None):
		return
	frappe.local._commera_selling_currencies_dirty = True
	if not getattr(frappe.local, "_commera_selling_currencies_hooks", False):
		frappe.local._commera_selling_currencies_hooks = True
		frappe.db.after_commit.add(_flush_selling_currencies_cache)
		frappe.db.after_rollback.add(_reset_selling_currencies_dirty)


def _can_use_cache() -> bool:
	if frappe.flags.in_test and not frappe.flags.get("enable_storefront_cache_in_test"):
		return False
	return not getattr(frappe.local, "_commera_selling_currencies_dirty", False)


def _load_selling_currencies() -> list[str]:
	currencies = frappe.get_all(
		"Price List", filters={"enabled": 1, "selling": 1}, pluck="currency", distinct=True
	)
	return sorted({*currencies, get_store_currency()})


def _flush_selling_currencies_cache() -> None:
	_reset_selling_currencies_dirty()
	frappe.cache.delete_value(SELLING_CURRENCIES_CACHE_KEY)


def _reset_selling_currencies_dirty() -> None:
	frappe.local._commera_selling_currencies_dirty = False
	frappe.local._commera_selling_currencies_hooks = False


def get_ecommerce_warehouse() -> str | None:
	return frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
