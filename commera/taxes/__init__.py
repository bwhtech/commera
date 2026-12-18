"""Opt-in store taxes on ERPNext's tax records, with India Compliance's GST where it is installed."""

from commera.taxes.service import get_store_tax_context

__all__ = ["get_store_tax_context"]
