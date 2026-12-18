"""Dedicated /demo launchpad page for demo.commera.cloud."""

from __future__ import annotations

import frappe

from commera.demo import DEMO_BUYER_GSTIN_DL, DEMO_BUYER_GSTIN_MH, DEMO_COMPANY_GSTIN, is_demo_mode
from commera.demo.api import get_demo_state

no_cache = 1


def _find_showcase_products() -> list[dict]:
	wanted = (
		("Handloom Linen Overshirt", "Color + Size (2 options)", "12% GST · HSN 62052000"),
		("Full-Grain Leather Studio Tote", "Color only (1 option)", "18% GST · HSN 42022110"),
		("Chikmagalur Single-Estate Coffee", "Pack size tiered pricing (1 option)", "5% GST · HSN 09012110"),
		("Hand-Hammered Brass Espresso Tamper", "Simple product (no options)", "12% GST · HSN 69120010"),
	)
	items = []
	for title, variant_note, tax_note in wanted:
		route = frappe.db.get_value(
			"Style Attribute Variant",
			{"item_style": title, "is_published": 1},
			"route",
			order_by="creation asc",
		)
		if route:
			items.append(
				{
					"title": title,
					"href": f"/products/{route}",
					"variant_note": variant_note,
					"tax_note": tax_note,
				}
			)
	return items


def get_context(context):
	if not is_demo_mode():
		raise frappe.PageDoesNotExistError

	context.no_cache = 1
	context.demo = get_demo_state()
	context.showcase_products = _find_showcase_products()
	context.seller_gstin = DEMO_COMPANY_GSTIN
	context.buyer_gstin_mh = DEMO_BUYER_GSTIN_MH
	context.buyer_gstin_dl = DEMO_BUYER_GSTIN_DL
	context.title = "Commera Live Demo — Kora & Loom"
