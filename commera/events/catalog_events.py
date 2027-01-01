"""Fires the product, stock, and storefront content events, once per transaction for each record."""

from collections import defaultdict

import frappe
from frappe.utils import cstr, flt, nowdate
from frappe.utils.data import sha256_hash

from commera.catalog.stock import get_available_stock, get_available_stocks, get_low_stock_levels
from commera.catalog.variants import is_listed_item
from commera.events.outbox import fire_event, fire_queued_event, get_event_handlers
from commera.platform.store_config import get_ecommerce_warehouse
from commera.platform.transaction_batch import get_transaction_batch
from commera.sdk import STORE_ORDER_TYPE
from commera.storefront.cache import bump_stock

CHANGED_PRODUCTS_FLAG = "commera_changed_products"
CHANGED_ITEMS_FLAG = "commera_changed_items"
CHANGED_STOREFRONT_FLAG = "commera_changed_storefront"


def on_item_update(doc, method=None):
	# A new Item is a product being created or a size being added; the option save that lists it announces it.
	if not doc.flags.in_insert:
		add_changed_products([doc.variant_of or doc.name], "details")


def on_style_attribute_variant_update(doc, method=None):
	if not doc.flags.in_insert:
		add_changed_products(
			[doc.item_style], "published" if doc.has_value_changed("is_published") else "options"
		)


def on_style_attribute_variant_trash(doc, method=None):
	add_changed_products([doc.item_style], "published")


def on_item_group_change(doc, method=None):
	add_storefront_change("collection_updated", doc.doctype, doc.name)


def on_shop_web_page_change(doc, method=None):
	add_storefront_change("page_updated", doc.doctype, doc.name, {"route": doc.route})


def on_menu_change(doc, method=None):
	# The menu, footer and branding are one record to a storefront, so every change is one event.
	add_storefront_change("menu_updated", "Commera Settings", "Commera Settings")


def add_storefront_change(event: str, reference_doctype: str, reference_name: str, data: dict | None = None):
	if not get_event_handlers(event):
		return
	changes = get_transaction_batch(CHANGED_STOREFRONT_FLAG, dict, enqueue_storefront_changes)
	changes[(event, reference_doctype, reference_name)] = data or {}


def enqueue_storefront_changes():
	for (event, reference_doctype, reference_name), data in (
		frappe.local.flags.pop(CHANGED_STOREFRONT_FLAG, None) or {}
	).items():
		frappe.enqueue(
			fire_queued_event,
			event_name=event,
			reference_doctype=reference_doctype,
			reference_name=reference_name,
			data=data,
			repeatable=True,
		)


def on_item_price_change(doc, method=None):
	if doc.selling and get_event_handlers("product_updated"):
		item_template = frappe.db.get_value("Item", doc.item_code, "variant_of") or doc.item_code
		add_changed_products([item_template], "price")


def add_changed_products(item_templates: list[str] | set[str], change: str):
	if not item_templates or not get_event_handlers("product_updated"):
		return

	changed_products = get_transaction_batch(
		CHANGED_PRODUCTS_FLAG, lambda: defaultdict(set), enqueue_product_updated
	)
	for item_template in item_templates:
		if item_template:
			changed_products[cstr(item_template)].add(change)


def reset_changed_products():
	frappe.local.flags.pop(CHANGED_PRODUCTS_FLAG, None)


def enqueue_product_updated():
	changed_products = frappe.local.flags.pop(CHANGED_PRODUCTS_FLAG, None) or {}
	for item_code, changes in changed_products.items():
		# No job_id: deduplicating against a queued job would drop this transaction's changes.
		frappe.enqueue(fire_product_updated, item_code=item_code, changed=sorted(changes))


def fire_product_updated(item_code: str, changed: list[str]):
	if not get_event_handlers("product_updated") or not frappe.db.exists("Item", item_code):
		return
	# An unpublish can take the product off the storefront, and apps still need to hear about it.
	if "published" not in changed and not is_listed_item(item_code):
		return

	fire_event(
		"product_updated",
		"Item",
		item_code,
		data={"item_code": item_code, "changed": changed},
		repeatable=True,
	)


def on_stock_ledger_entry_insert(doc, method=None):
	if doc.warehouse == get_ecommerce_warehouse():
		add_changed_items([doc.item_code])


def on_sales_order_stock_reservation(doc, method=None):
	"""Submitting or cancelling an order reserves or releases stock without touching the stock ledger."""
	warehouse = get_ecommerce_warehouse()
	add_changed_items([row.item_code for row in doc.items if row.warehouse == warehouse])


def on_unconfirmed_order_change(doc, method=None):
	if doc.order_type != STORE_ORDER_TYPE:
		return
	on_sales_order_stock_reservation(doc)
	bump_stock()


def add_changed_items(item_codes: list[str]):
	if not item_codes or not get_event_handlers("inventory_changed"):
		return

	# One job per item per transaction: deduplicate only sees jobs already in the queue.
	get_transaction_batch(CHANGED_ITEMS_FLAG, set, enqueue_inventory_changed).update(item_codes)


def enqueue_inventory_changed():
	for item_code in frappe.local.flags.pop(CHANGED_ITEMS_FLAG, None) or ():
		frappe.enqueue(
			fire_inventory_changed,
			item_code=item_code,
			job_id=f"commera-inventory::{item_code}",
			deduplicate=True,
		)


def fire_inventory_changed(item_code: str):
	if not get_event_handlers("inventory_changed") or not is_listed_item(item_code):
		return

	warehouse = get_ecommerce_warehouse()
	actual_qty = frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "actual_qty")
	fire_event(
		"inventory_changed",
		"Item",
		item_code,
		data={
			"warehouse": warehouse,
			"actual_qty": flt(actual_qty),
			"available_qty": get_available_stock(item_code, warehouse)["stock_qty"],
		},
		repeatable=True,
	)


def fire_low_stock(sales_order: str):
	"""Fire stock_low for the order's items that are low or sold out, once a day for each item and state."""
	item_codes = frappe.get_all(
		"Sales Order Item", filters={"parent": sales_order}, pluck="item_code", distinct=True
	)
	levels = get_low_stock_levels(item_codes)
	for item_code, stock in get_available_stocks(item_codes, get_ecommerce_warehouse()).items():
		if stock["unlimited"] or stock["stock_qty"] > levels[item_code]:
			continue
		state = "low" if stock["in_stock"] else "out"
		fire_event(
			"stock_low",
			"Item",
			item_code,
			data={"available_qty": stock["stock_qty"]},
			key=f"{state}-{nowdate()}-{sha256_hash(item_code)[:20]}",
		)
