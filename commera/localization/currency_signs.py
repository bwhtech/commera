import frappe
from frappe.utils.caching import request_cache

from commera.platform.store_config import (
	CURRENCY_SIGNS,
	CURRENCY_TEXT_SYMBOLS,
	get_selling_currencies,
	get_store_currency,
)


def get_currency_symbol(currency: str | None = None):
	"""The symbol the storefront prints. None when Global Defaults hide the symbols, as fmt_money does."""
	currency = currency or get_store_currency()
	if is_currency_symbol_hidden():
		return ""
	if currency in CURRENCY_SIGNS:
		return CURRENCY_SIGNS[currency]
	if currency in CURRENCY_TEXT_SYMBOLS:
		return CURRENCY_TEXT_SYMBOLS[currency]
	# A code needs a gap before the amount; a plain space collapses inside the flex price wrappers.
	return frappe.get_cached_value("Currency", currency, "symbol") or f"{currency}\u00a0"


def is_currency_symbol_hidden() -> bool:
	return frappe.defaults.get_global_default("hide_currency_symbol") in ("1", "Yes")


@request_cache
def get_currency_symbols() -> dict[str, str]:
	return {currency: get_currency_symbol(currency) for currency in get_selling_currencies()}
