# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import create_batch
from frappe.utils.data import cint, cstr, flt

from commera.catalog.collection_products import (
	add_category_collection,
	add_collection_products,
	save_legacy_collections,
	set_collections,
)
from commera.catalog.collections import (
	add_to_category_collection,
	parse_collections,
	save_category,
	save_product_collections,
	save_variant_collections,
)
from commera.catalog.listing import get_product_chain
from commera.catalog.option_rules import (
	DEFAULT_SIZE_VALUE,
	SIZE_ATTRIBUTE,
	TITLE_MAX_LENGTH,
	ensure_attribute_exists,
	get_default_stock_uom,
	get_new_product_title_limit,
)
from commera.catalog.options import (
	get_option_axes,
	get_wanted_combinations,
	parse_options,
	rename_product_options,
	set_product_variants,
)
from commera.catalog.pricing import apply_variant_prices, require_variant_pricing_permissions
from commera.catalog.publish import get_publish_blockers, save_publish_state
from commera.catalog.variant_jobs import ASYNC_VARIANT_THRESHOLD, enqueue_product_variants
from commera.catalog.variants import get_category
from commera.customers.party import get_unreserved_name
from commera.gift_cards.checkout import is_gift_card_item
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE, get_store_company
from commera.storefront.cache import bump_catalog
from commera.taxes.service import (
	apply_product_tax,
	get_base_tax_row,
	set_new_product_hsn,
	set_new_product_tax,
	sync_variants,
)

# Every doctype that makes a product historical, in the order a merchant would recognise. Storefront
# Analytics Event is a plain Link to Item that hooks.py deliberately does not ignore on delete.
HISTORY_BLOCKERS = (
	"Sales Order Item",
	"Delivery Note Item",
	"Sales Invoice Item",
	"Packing Slip Item",
	"Quotation Item",
	"Material Request Item",
	"Stock Ledger Entry",
	"Storefront Analytics Event",
)

# ERPNext's Item.on_trash deletes these itself before the link check runs, so pre-checks ignore them.
CLEARED_ON_ITEM_TRASH = ("Bin", "Item Price", "Commera Collection")


def check_title_length(title: str, limit: int = TITLE_MAX_LENGTH):
	if len(title) > limit:
		frappe.throw(_("Use {0} characters or fewer for the title.").format(limit))


def check_option_names_fit(item_template: str, option_attribute: str | None, options) -> None:
	"""Edit options names a new "<template> <option>" and "<template> - <value>" too, so a value the product's
	name leaves no room for is refused in plain words, not as a database error."""
	room = TITLE_MAX_LENGTH - len(item_template)
	if option_attribute and len(f" {option_attribute}") > room:
		frappe.throw(_("This product's name is too long to switch to {0}.").format(option_attribute))
	for option in options:
		if len(f" - {option}") > room:
			frappe.throw(
				_("“{0}” is too long for this product. Use {1} characters or fewer.").format(option, room - 3)
			)


def save_product(
	title: str,
	category: str | None = None,
	collections: list | str | None = None,
	options: list | str | None = None,
	price: float | str | None = None,
	sale_price: float | str | None = None,
	combinations: list | str | None = None,
	new_category: str | None = None,
	*,
	allow_background: bool = True,
) -> dict:
	frappe.has_permission("Item", ptype="create", throw=True)

	title = cstr(title).strip()
	if not title:
		frappe.throw(_("Enter a product title"))

	item_code = get_unreserved_name("Item", title)
	if frappe.db.exists("Item", item_code):
		frappe.throw(
			_("A product called {0} already exists. Give this one a different title.").format(title),
			frappe.DuplicateEntryError,
		)

	if new_category and not frappe.db.exists("Item Group", cstr(new_category).strip()):
		category = save_category(new_category)["name"]
	if not cstr(category).strip():
		frappe.throw(_("Choose a category."))
	category = get_category(category)
	add_category_collection(category)
	collections = parse_collections(collections)
	combinations = frappe.parse_json(combinations) if combinations is not None else None
	if combinations is not None and not isinstance(combinations, list):
		frappe.throw(_("Combinations could not be read"))
	# A store that has never sold a garment has no "Size" attribute, and the hidden size still
	# needs one to live on — otherwise a book is uncreatable on a fresh site.
	ensure_attribute_exists(SIZE_ATTRIBUTE, DEFAULT_SIZE_VALUE, "OS")
	options = parse_options(options, None if combinations is None else len(combinations))
	axes = get_option_axes(
		options, title_pages=[attribute for attribute, _values in options] in ([], [SIZE_ATTRIBUTE])
	)
	if flt(price) > 0 and flt(sale_price) > 0 and flt(price) < flt(sale_price):
		frappe.throw(_("Original price cannot be lower than the sale price."))
	check_title_length(title, get_new_product_title_limit(*axes[0]) - len(item_code) + len(title))
	wanted = get_wanted_combinations(options, axes, combinations)

	item_template = frappe.new_doc("Item")
	item_template.item_code = item_code
	item_template.item_name = title
	set_collections(item_template, [category])
	item_template.stock_uom = get_default_stock_uom()
	item_template.is_stock_item = 1
	item_template.has_variants = 1
	item_template.variant_based_on = "Item Attribute"
	for attribute, _values in axes:
		item_template.append("attributes", {"attribute": attribute})
	set_new_product_tax(item_template)
	set_new_product_hsn(item_template)
	item_template.insert()

	configurator = frappe.new_doc("Style Attribute Configurator")
	configurator.item_template = item_template.name
	configurator.item_attribute = axes[0][0]
	configurator.flags.skip_variant_generation = True
	configurator.insert()
	if collections:
		add_collection_products({name: [configurator.name] for name in collections})
		save_legacy_collections([item_template.name])

	attributes = [attribute for attribute, _values in axes]
	if allow_background and len(wanted) > ASYNC_VARIANT_THRESHOLD:
		if flt(price) > 0 or flt(sale_price) > 0:
			require_variant_pricing_permissions(item_template.name)
		return enqueue_product_variants(
			item_template=item_template.name,
			configurator_name=configurator.name,
			attributes=attributes,
			wanted=wanted,
			total_to_create=len(wanted),
			price=price,
			sale_price=sale_price,
			mode="create",
		)

	set_product_variants(item_template.name, configurator, attributes, wanted)

	if flt(price) > 0 or flt(sale_price) > 0:
		apply_variant_prices(item_template.name, default_rate=price, sale_rate=sale_price)

	return {"name": item_template.name}


def check_gift_card_tax(item, tax_template: str):
	"""Tax is charged on what a gift card buys, so a rate on the card itself would tax the shopper twice."""
	base = get_base_tax_row(item.taxes, get_store_company())
	if cstr(tax_template).strip() != (base.item_tax_template if base else ""):
		frappe.throw(_("Gift cards are sold without tax. Tax is charged when the card is spent."))


def update_product_doc(
	item_template: str,
	title: str | None = None,
	category: str | None = None,
	description: str | None = None,
	disabled: int | str | None = None,
	collections: list | str | None = None,
	tax_template: str | None = None,
	gst_hsn_code: str | None = None,
) -> dict:
	"""`tax_template` "" resets the product to its category's rate; `gst_hsn_code` "" clears the code."""
	item = frappe.get_doc("Item", item_template)
	previous_title = item.item_name
	if title is not None:
		# Item.validate backfills a blank item_name from item_code, so a cleared title silently survives.
		title = cstr(title).strip()
		if not title:
			frappe.throw(_("Title is required."))
		check_title_length(title)
		item.item_name = title
	previous_category = item.item_group
	if category is not None:
		item.item_group = get_category(category)
	if collections is not None:
		collections = parse_collections(collections)
	if description is not None:
		item.description = description
	if disabled is not None:
		item.disabled = cint(disabled)
	if tax_template is not None and is_gift_card_item(item.name):
		check_gift_card_tax(item, tax_template)
	changes_tax = tax_template is not None or gst_hsn_code is not None
	previous_tax = (
		apply_product_tax(item, tax_template=tax_template, hsn_code=gst_hsn_code) if changes_tax else None
	)
	item.save()
	if changes_tax:
		sync_variants(item, previous_tax, tax_template=tax_template, hsn_code=gst_hsn_code)

	if item.item_name != previous_title:
		rename_product_options(item.name, previous_title, item.item_name)
	if collections is not None:
		save_product_collections(item.name, collections)
	if item.item_group != previous_category:
		save_variant_collections([item.name])
		add_to_category_collection(item.name, item.item_group)
	if disabled is not None and cint(disabled) == 1:
		unpublish_product_variants(item.name)

	return {"name": item.name}


def unpublish_product_variants(item_template: str) -> None:
	configurators = frappe.get_all(
		"Style Attribute Configurator", filters={"item_template": item_template}, pluck="name"
	)
	if not configurators:
		return
	published = frappe.get_all(
		"Style Attribute Variant",
		filters={"configurator": ["in", configurators], "is_published": 1},
		pluck="name",
	)
	if published:
		save_publish_state(0, published)


def check_product_has_no_history(title: str, item_codes: list) -> None:
	"""Refuse a product any document still refers to, one query per doctype however many sizes it has.
	A cancelled order still carries its lines, so docstatus is deliberately not filtered on."""
	messages = {
		"Sales Order Item": _("{0} has been ordered before, so it cannot be deleted."),
		"Delivery Note Item": _("{0} has been shipped before, so it cannot be deleted."),
		"Sales Invoice Item": _("{0} has been invoiced before, so it cannot be deleted."),
		"Packing Slip Item": _("{0} is on a packing slip, so it cannot be deleted."),
		"Quotation Item": _("{0} has been quoted before, so it cannot be deleted."),
		"Material Request Item": _("{0} is on a material request, so it cannot be deleted."),
		"Stock Ledger Entry": _("{0} has stock movement against it, so it cannot be deleted."),
		"Storefront Analytics Event": _("{0} has been viewed by shoppers, so it cannot be deleted."),
	}
	for doctype in HISTORY_BLOCKERS:
		for item_code_chunk in create_batch(item_codes, IN_CLAUSE_CHUNK_SIZE):
			if frappe.get_all(doctype, filters={"item_code": ["in", item_code_chunk]}, limit=1):
				frappe.throw(
					f"{messages[doctype].format(title)} {_('Archive it instead.')}",
					title=_("This product has a history"),
				)


def check_document_links_deletable(doctype: str, name: str, doomed: set[tuple[str, str]]) -> None:
	from frappe.model.delete_doc import get_linked_docs, raise_link_exists_exception

	document = frappe.get_doc(doctype, name)
	for link in get_linked_docs(document):
		reference = (link["reference_doctype"], cstr(link["reference_docname"]))
		if reference in doomed or link["reference_doctype"] in CLEARED_ON_ITEM_TRASH:
			continue
		raise_link_exists_exception(document, link["reference_doctype"], link["reference_docname"])


def check_product_chain_is_deletable(chain: dict, item_template: str | int) -> None:
	"""Ask the framework whether every document in the chain may go, before any of them does.
	frappe.delete_doc deletes attachments before it checks links, and the rollback restores SQL, not disk."""
	documents = [
		*(("Style Attribute Variant", name) for name in chain["variants"]),
		*(("Style Attribute Configurator", name) for name in chain["configurators"]),
		*(("Item", item_code) for item_code in chain["item_codes"]),
		("Item", cstr(item_template)),
	]
	doomed = {(doctype, cstr(name)) for doctype, name in documents}

	# ponytail: one load per document because get_linked_docs takes a document; batch if options grow.
	for doctype, name in documents:
		check_document_links_deletable(doctype, name, doomed)


def delete_product_chain(item_template: str | int) -> dict:
	"""Remove a product nothing refers to, options and sellable sizes included.
	A product with any history stays - see check_product_has_no_history."""
	title = frappe.db.get_value("Item", item_template, "item_name")
	if title is None:
		frappe.throw(_("Product {0} not found").format(item_template))

	chain = get_product_chain(item_template)
	chain["item_codes"] = list(
		{*chain["item_codes"], *frappe.get_all("Item", filters={"variant_of": item_template}, pluck="name")}
	)
	check_product_has_no_history(title, [cstr(item_template), *chain["item_codes"]])
	check_product_chain_is_deletable(chain, item_template)

	# Options first, then their configurators, then the sellable items, then the product itself.
	for variant_name in chain["variants"]:
		frappe.delete_doc("Style Attribute Variant", variant_name)
	for configurator in chain["configurators"]:
		frappe.delete_doc("Style Attribute Configurator", configurator)
	for item_code in chain["item_codes"]:
		frappe.delete_doc("Item", item_code)
	frappe.delete_doc("Item", item_template)

	return {"deleted": item_template}


def set_product_restock_level(
	item_template: str | int, level: int | str, item_codes: list | None = None
) -> dict:
	"""Write Item.safety_stock on a product's sizes (all, or only `item_codes`) without ERPNext auto-reorder."""
	level = cint(level)
	if level < 0:
		frappe.throw(_("A restock level cannot be negative."))
	if not cint(frappe.db.get_value("Item", item_template, "is_stock_item")):
		frappe.throw(_("Stock is not tracked for this product."))

	product_item_codes = get_product_chain(item_template)["item_codes"]
	if not product_item_codes:
		frappe.throw(_("This product has no sizes to watch yet."))

	if item_codes is None:
		item_codes = product_item_codes
	elif not item_codes or {cstr(code) for code in item_codes} - {cstr(code) for code in product_item_codes}:
		frappe.throw(_("Choose variants of this product."))

	frappe.db.set_value("Item", {"name": ["in", item_codes]}, "safety_stock", level)
	bump_catalog()

	return {"item_codes": item_codes, "level": level}


def update_variant_published(variant_name: str, publish: int) -> None:
	variant = frappe.get_doc("Style Attribute Variant", variant_name)
	variant.is_published = publish
	variant.save()


def save_product_published(item_template: str, publish: int | str) -> tuple[dict, bool]:
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)

	publish = cint(publish)
	configurators = frappe.get_all(
		"Style Attribute Configurator", filters={"item_template": item_template}, pluck="name"
	)
	if not configurators:
		return {"updated": [], "skipped": []}, False

	variants = frappe.get_all(
		"Style Attribute Variant",
		filters={"configurator": ["in", configurators]},
		fields=["name", "attribute_value", "display_name", "is_published"],
	)
	variant_names = [row.name for row in variants]

	blockers = get_publish_blockers(variant_names) if publish else {}

	updated = []
	skipped = []
	for row in variants:
		label = row.attribute_value or row.display_name
		if blockers.get(row.name):
			skipped.append({"option": label, "blockers": blockers[row.name]})
			continue

		# ponytail: one save per option so validation and route generation still run.
		update_variant_published(row.name, publish)
		updated.append(label)

	went_live = bool(publish) and any(not row.is_published and not blockers.get(row.name) for row in variants)
	return {"updated": updated, "skipped": skipped}, went_live
