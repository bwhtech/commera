"""Dedicated /demo launchpad page for demo.commera.app."""

from __future__ import annotations

import frappe

from commera.demo import DEMO_BUYER_GSTIN_DL, DEMO_BUYER_GSTIN_MH, is_demo_mode
from commera.demo.api import get_demo_state

no_cache = 1


def get_context(context):
	if not is_demo_mode():
		raise frappe.PageDoesNotExistError

	context.no_cache = 1
	context.demo = get_demo_state()
	context.buyer_gstin_mh = DEMO_BUYER_GSTIN_MH
	context.buyer_gstin_dl = DEMO_BUYER_GSTIN_DL
	context.title = "Explore the demo store | Commera"
