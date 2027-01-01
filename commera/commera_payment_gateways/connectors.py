from collections.abc import Iterator
from contextlib import contextmanager

import frappe
from bwh_payments_core.contract import PaymentGatewayBase
from frappe import _
from frappe.utils.caching import redis_cache

from commera.plugins import providers as registry

KIND = "payment_connectors"
PROFILE_DOCTYPE = "Payment Gateway Profile"


def get_connector_doctypes() -> list[str]:
	return registry.get_provider_doctypes(KIND)


def get_connector_class(settings_doctype: str) -> type[PaymentGatewayBase]:
	return registry.get_provider_class(KIND, settings_doctype, PaymentGatewayBase)


@contextmanager
def use_connectors(connectors: dict[str, PaymentGatewayBase]) -> Iterator[None]:
	with registry.use_providers(KIND, connectors):
		yield


def get_gateway_class(gateway: str | None) -> type[PaymentGatewayBase] | None:
	"""None for a profile kept for history only, or one whose connector is no longer installed."""
	overrides = registry.get_provider_overrides(KIND)
	if overrides is not None:
		connector = overrides.get(gateway)
		if connector is None:
			return None
		return connector if isinstance(connector, type) else type(connector)
	settings = frappe.get_cached_value(PROFILE_DOCTYPE, gateway, "gateway_settings") if gateway else None
	return get_connector_class(settings) if settings in get_connector_doctypes() else None


def is_phone_collected(gateway: str | None) -> bool:
	return bool(getattr(get_gateway_class(gateway), "collects_phone", False))


def get_available_payment_modes() -> list[str]:
	overrides = registry.get_provider_overrides(KIND)
	if overrides is not None:
		return list(overrides)
	return _get_enabled_payment_modes()


@redis_cache(ttl=60 * 60)
def _get_enabled_payment_modes() -> list[str]:
	return frappe.get_all(PROFILE_DOCTYPE, filters={"enabled": 1}, pluck="name")


get_available_payment_modes.clear_cache = _get_enabled_payment_modes.clear_cache


def clear_available_payment_modes():
	_get_enabled_payment_modes.clear_cache()
	frappe.db.after_commit.add(_get_enabled_payment_modes.clear_cache)
	frappe.db.after_rollback.add(_get_enabled_payment_modes.clear_cache)


def get_payment_modes_for_currency(currency: str | None = None) -> list[str]:
	if not currency:
		return get_available_payment_modes()
	return [
		gateway
		for gateway in get_available_payment_modes()
		if (supported := get_supported_currencies(gateway)) is None or currency.upper() in supported
	]


def get_supported_currencies(gateway: str) -> tuple[str, ...] | None:
	overrides = registry.get_provider_overrides(KIND)
	if overrides is not None:
		connector = overrides.get(gateway)
		return connector.supported_currencies() if connector else None
	settings = frappe.get_cached_value(PROFILE_DOCTYPE, gateway, "gateway_settings")
	return frappe.get_cached_doc(settings).supported_currencies()


def resolve_payment_mode(payment_mode: str) -> str | None:
	requested = (payment_mode or "").strip().casefold()
	if not requested:
		return None
	for gateway in get_available_payment_modes():
		if gateway.casefold() == requested:
			return gateway
	return None


def refuse_bwh_payments(app_name: str):
	if app_name == "bwh_payments":
		frappe.throw(_("Payments are part of Commera, so bwh_payments cannot be installed alongside it."))


def validate_connectors(app_name: str | None = None):
	if problems := registry.get_provider_problems(KIND, PaymentGatewayBase):
		frappe.throw("<br>".join(problems), registry.ProviderNotRegisteredError)
