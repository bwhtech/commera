# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Gift card product creation, item flags, and compare-at price guardrails."""

from __future__ import annotations

import math

import frappe
from erpnext.controllers.item_variant import create_variant
from frappe import _
from frappe.utils import nowdate
from frappe.utils.data import cint, cstr, flt

from commera.catalog.collection_products import (
	add_category_collection,
	add_collection_products,
	save_legacy_collections,
	set_collections,
)
from commera.catalog.collections import parse_collections, save_category
from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	DEFAULT_OPTION_VALUE,
	ensure_attribute_exists,
	get_default_stock_uom,
	get_new_product_title_limit,
	get_variant_title,
)
from commera.catalog.options import add_missing_attribute_values, fit_variant_names
from commera.catalog.pricing import (
	get_selling_price_lists,
	require_variant_pricing_permissions,
	upsert_item_prices,
)
from commera.catalog.products import check_title_length, save_product_published
from commera.catalog.variants import get_category, get_combination_key, sync_variant_options
from commera.customers.party import get_unreserved_name
from commera.gift_cards.accounting import SETTINGS_DOCTYPE, ensure_gift_card_accounting
from commera.gift_cards.checkout import get_gift_card_item_codes, is_gift_card_item
from commera.gift_cards.queries import get_currency_precision
from commera.platform.store_config import get_store_company, get_store_currency
from commera.taxes.regional import india
from commera.taxes.service import is_hsn_shown

DENOMINATION_ATTRIBUTE = "Denomination"
DEFAULT_GIFT_CARD_CATEGORY = "Gift Cards"
# "Other services n.e.c.": the GST list has no code of its own for gift cards or vouchers.
DEFAULT_GIFT_CARD_HSN = "999799"
GIFT_CARD_ITEM_FIELDS = (
	"is_stock_item",
	"weight_per_unit",
	"commera_is_gift_card",
	"commera_gift_card_expiry_days",
	"commera_gift_card_template_suffix",
)


def create_gift_card_product(
	title: str,
	denominations: list | str,
	*,
	category: str | None = None,
	collections: list | str | None = None,
	description: str | None = None,
	expiry_days: int | None = None,
	template_suffix: str | None = None,
	publish: int | bool = 0,
	gst_hsn_code: str | None = None,
) -> dict:
	"""Create a non-stock, tax-exempt gift card product template and fixed denomination variants."""
	frappe.has_permission("Item", ptype="create", throw=True)
	frappe.has_permission("Item Price", ptype="create", throw=True)

	clean_title = cstr(title).strip()
	if not clean_title:
		frappe.throw(_("Enter a product title."))

	company = get_store_company()
	currency = get_store_currency(company) if company else None
	parsed_denominations = parse_denominations(denominations, currency)
	resolved_expiry_days = validate_expiry_days(expiry_days)
	clean_suffix = cstr(template_suffix).strip() or None

	item_code = get_unreserved_name("Item", clean_title)
	if frappe.db.exists("Item", item_code):
		frappe.throw(
			_("A product called {0} already exists. Give this one a different title.").format(clean_title),
			frappe.DuplicateEntryError,
		)

	accounting = resolve_product_accounting(company)
	default_price_list, _sale_price_list = get_selling_price_lists()

	resolved_category = resolve_gift_card_category(category)
	hsn_code = resolve_gift_card_hsn(gst_hsn_code, resolved_category)
	add_category_collection(resolved_category)
	parsed_collections = parse_collections(collections)

	labels = [format_denomination_label(amount, currency) for amount in parsed_denominations]
	ensure_attribute_exists(DEFAULT_OPTION_ATTRIBUTE, DEFAULT_OPTION_VALUE, "STD")
	ensure_attribute_exists(DENOMINATION_ATTRIBUTE, labels[0], f"D{labels[0]}")
	canonical_labels = add_missing_attribute_values(DENOMINATION_ATTRIBUTE, labels)

	check_title_length(
		clean_title,
		get_new_product_title_limit(DEFAULT_OPTION_ATTRIBUTE, [DEFAULT_OPTION_VALUE])
		- len(item_code)
		+ len(clean_title),
	)

	template = build_gift_card_template(
		item_code=item_code,
		title=clean_title,
		category=resolved_category,
		description=description,
		expiry_days=resolved_expiry_days,
		template_suffix=clean_suffix,
		company=accounting["company"],
		liability_account=accounting["liability_account"],
		tax_template=accounting["tax_exempt_item_tax_template"],
	)
	set_hsn_code(template, hsn_code)
	template.insert()

	configurator = frappe.new_doc("Style Attribute Configurator")
	configurator.item_template = template.name
	configurator.item_attribute = DEFAULT_OPTION_ATTRIBUTE
	configurator.flags.skip_variant_generation = True
	configurator.insert()

	if parsed_collections:
		add_collection_products({name: [configurator.name] for name in parsed_collections})
		save_legacy_collections([template.name])

	attributes = [DEFAULT_OPTION_ATTRIBUTE, DENOMINATION_ATTRIBUTE]
	wanted = {}
	item_code_by_key = {}
	variant_rows = []
	rate_by_key = {}

	for label, amount in zip(canonical_labels, parsed_denominations, strict=True):
		values = (DEFAULT_OPTION_VALUE, label)
		key = get_combination_key(values)
		wanted[key] = values
		variant = build_gift_card_variant(
			template_name=template.name,
			title=clean_title,
			attributes=attributes,
			values=values,
			expiry_days=resolved_expiry_days,
			template_suffix=clean_suffix,
			company=accounting["company"],
			liability_account=accounting["liability_account"],
			tax_template=accounting["tax_exempt_item_tax_template"],
		)
		set_hsn_code(variant, hsn_code)
		variant.insert()
		item_code_by_key[key] = variant.name
		rate_by_key[(variant.name, default_price_list)] = amount
		variant_rows.append({"item_code": variant.name, "label": label, "amount": amount})

	sync_variant_options(configurator.name, template.name, attributes, wanted, item_code_by_key)
	upsert_item_prices(
		rate_by_key,
		item_template=template.name,
		overwrite_existing=True,
		allow_background=False,
	)

	if cint(publish):
		save_product_published(template.name, 1)

	product_variant = frappe.db.get_value(
		"Style Attribute Variant",
		{"configurator": configurator.name},
		["name", "route", "is_published"],
		as_dict=True,
	)
	return {
		"item_template": template.name,
		"configurator": configurator.name,
		"variant": product_variant.name if product_variant else None,
		"handle": product_variant.route if product_variant else None,
		"is_published": cint(product_variant.is_published) if product_variant else 0,
		"variants": variant_rows,
	}


def check_price_is_editable(item_template: str) -> None:
	if is_gift_card_item(item_template):
		frappe.throw(_("A gift card sells for its amount. Add or remove amounts under Options instead."))


def get_amounts(attributes: list, combinations) -> list[float]:
	"""The amount each combination of option values sells for."""
	if DENOMINATION_ATTRIBUTE not in attributes:
		frappe.throw(
			_("Keep the {0} option. It holds the gift card's amounts.").format(DENOMINATION_ATTRIBUTE)
		)
	position = attributes.index(DENOMINATION_ATTRIBUTE)
	currency = get_store_currency()
	return [parse_amount(values[position], currency) for values in combinations]


def parse_amount(label: str, currency: str | None) -> float:
	amount = flt(label, get_currency_precision(currency))
	if not math.isfinite(amount) or amount <= 0:
		frappe.throw(_("{0} is not an amount. Enter a number above zero.").format(label))
	return amount


def price_added_amounts(item_template: str, attributes: list, added_entries: list, **options) -> None:
	"""Writes both price lists, so an amount added back drops any other price it was given before."""
	if not added_entries:
		return
	require_variant_pricing_permissions(item_template)
	amounts = get_amounts(attributes, [values for values, _item_code in added_entries])
	rate_by_key = {
		(item_code, price_list): amount
		for (_values, item_code), amount in zip(added_entries, amounts, strict=True)
		for price_list in get_selling_price_lists()
		if price_list
	}
	upsert_item_prices(rate_by_key, item_template=item_template, **options)


def set_up_added_amount(item_template: str, variant) -> None:
	"""Item Variant Settings may leave out the fields that make a variant a gift card."""
	template = frappe.get_cached_doc("Item", item_template)
	for field in GIFT_CARD_ITEM_FIELDS:
		variant.set(field, template.get(field))
	set_hsn_code(variant, template.get("gst_hsn_code"))
	accounting = resolve_product_accounting(get_store_company())
	apply_gift_card_item_accounting(
		variant,
		accounting["company"],
		accounting["liability_account"],
		accounting["tax_exempt_item_tax_template"],
	)


def parse_denominations(denominations: list | str, currency: str | None = None) -> list[float]:
	raw = frappe.parse_json(denominations) if isinstance(denominations, str) else denominations
	if not isinstance(raw, list) or not raw:
		frappe.throw(_("Add at least one gift card denomination."))
	precision = get_currency_precision(currency)
	amounts = []
	for value in raw:
		amount = flt(value, precision)
		if amount <= 0:
			frappe.throw(_("Each gift card denomination must be greater than zero."))
		if amount not in amounts:
			amounts.append(amount)
	return sorted(amounts)


def validate_expiry_days(expiry_days: int | None) -> int:
	if expiry_days is None or expiry_days == "":
		return 0
	days = cint(expiry_days)
	if days < 0:
		frappe.throw(_("Gift card expiry days cannot be negative."))
	return days


def format_denomination_label(amount: float, currency: str | None = None) -> str:
	if float(amount).is_integer():
		return str(int(amount))
	return f"{flt(amount):.{get_currency_precision(currency)}f}".rstrip("0")


def resolve_product_accounting(company: str | None) -> dict:
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	ensured = ensure_gift_card_accounting(
		company,
		liability_account=settings.liability_account or None,
	)
	return {
		"company": ensured["company"],
		"liability_account": settings.liability_account or ensured["liability_account"],
		"tax_exempt_item_tax_template": settings.tax_exempt_item_tax_template
		or ensured["tax_exempt_item_tax_template"],
	}


def resolve_gift_card_category(category: str | None) -> str:
	if cstr(category).strip():
		return get_category(category)
	if frappe.db.exists("Item Group", DEFAULT_GIFT_CARD_CATEGORY):
		return DEFAULT_GIFT_CARD_CATEGORY
	return save_category(DEFAULT_GIFT_CARD_CATEGORY)["name"]


def get_gift_card_product_defaults() -> dict:
	"""The HSN / SAC code a new gift card product starts with, and whether the store needs one."""
	code = resolve_gift_card_hsn(None, DEFAULT_GIFT_CARD_CATEGORY)
	return {
		"show_hsn": is_hsn_shown(),
		"hsn_required": india.is_hsn_required(get_store_company()),
		"gst_hsn_code": code or "",
		"gst_hsn_label": india.get_hsn_label(code),
	}


def resolve_gift_card_hsn(hsn_code: str | None, category: str) -> str | None:
	"""The chosen code, else the category's own, else the default where the store's settings accept it."""
	if not is_hsn_shown():
		return None
	if code := cstr(hsn_code).strip():
		if not frappe.db.exists("GST HSN Code", code):
			frappe.throw(_("Choose an HSN / SAC code from the list."))
		return code
	if code := india.get_category_hsn(category):
		return code
	is_long_enough = len(DEFAULT_GIFT_CARD_HSN) >= india.get_min_hsn_digits()
	if is_long_enough and frappe.db.exists("GST HSN Code", DEFAULT_GIFT_CARD_HSN):
		return DEFAULT_GIFT_CARD_HSN
	return None


def set_hsn_code(item_doc, hsn_code: str | None) -> None:
	if hsn_code and item_doc.meta.has_field("gst_hsn_code"):
		item_doc.gst_hsn_code = hsn_code


def build_gift_card_template(
	*,
	item_code: str,
	title: str,
	category: str,
	description: str | None,
	expiry_days: int,
	template_suffix: str | None,
	company: str,
	liability_account: str,
	tax_template: str | None,
):
	template = frappe.new_doc("Item")
	template.item_code = item_code
	template.item_name = title
	set_collections(template, [category])
	template.stock_uom = get_default_stock_uom()
	template.is_stock_item = 0
	template.weight_per_unit = 0
	template.has_variants = 1
	template.variant_based_on = "Item Attribute"
	template.commera_is_gift_card = 1
	template.commera_gift_card_expiry_days = expiry_days
	template.commera_gift_card_template_suffix = template_suffix
	if description is not None:
		template.description = description
	template.append("attributes", {"attribute": DEFAULT_OPTION_ATTRIBUTE})
	template.append("attributes", {"attribute": DENOMINATION_ATTRIBUTE})
	apply_gift_card_item_accounting(template, company, liability_account, tax_template)
	return template


def build_gift_card_variant(
	*,
	template_name: str,
	title: str,
	attributes: list[str],
	values: tuple[str, ...],
	expiry_days: int,
	template_suffix: str | None,
	company: str,
	liability_account: str,
	tax_template: str | None,
):
	variant = create_variant(template_name, dict(zip(attributes, values, strict=True)))
	variant.item_name = get_variant_title(title, list(values))
	fit_variant_names(variant, template_name, title)
	variant.is_stock_item = 0
	variant.weight_per_unit = 0
	variant.commera_is_gift_card = 1
	variant.commera_gift_card_expiry_days = expiry_days
	variant.commera_gift_card_template_suffix = template_suffix
	apply_gift_card_item_accounting(variant, company, liability_account, tax_template)
	return variant


def apply_gift_card_item_accounting(
	item_doc, company: str, liability_account: str, tax_template: str | None
) -> None:
	default_row = next((row for row in item_doc.item_defaults if row.company == company), None)
	if default_row:
		default_row.income_account = liability_account
	else:
		item_doc.append("item_defaults", {"company": company, "income_account": liability_account})

	if tax_template and not any(row.item_tax_template == tax_template for row in item_doc.taxes):
		item_doc.append("taxes", {"item_tax_template": tax_template})


def get_compare_at_price_list_pairs() -> list[tuple[str, str]]:
	pairs: list[tuple[str, str]] = []
	settings = frappe.get_cached_doc("Commera Settings")
	if (
		settings.default_price_list
		and settings.sale_price_list
		and settings.default_price_list != settings.sale_price_list
	):
		pairs.append((settings.default_price_list, settings.sale_price_list))

	if frappe.db.exists("DocType", "Commera Market"):
		for row in frappe.get_all(
			"Commera Market",
			filters={"enabled": 1},
			fields=["compare_at_price_list", "sale_price_list"],
		):
			if (
				row.compare_at_price_list
				and row.sale_price_list
				and row.compare_at_price_list != row.sale_price_list
			):
				pair = (row.compare_at_price_list, row.sale_price_list)
				if pair not in pairs:
					pairs.append(pair)
	return pairs


def validate_gift_card_item_price(doc, method=None) -> None:
	"""Block compare-at sale pricing (sale rate below default rate) on gift card items."""
	if not cint(doc.get("selling")) or not is_gift_card_item(doc.get("item_code")):
		return
	pairs = get_compare_at_price_list_pairs()
	if not pairs:
		return

	rate = flt(doc.price_list_rate)
	for default_list, sale_list in pairs:
		if doc.price_list == sale_list:
			default_rate = get_active_item_price_rate(doc.item_code, default_list, exclude_name=doc.name)
			if default_rate is not None and rate < default_rate:
				frappe.throw(_("Compare-at sale pricing is not allowed on gift card products."))
		elif doc.price_list == default_list:
			sale_rate = get_active_item_price_rate(doc.item_code, sale_list, exclude_name=doc.name)
			if sale_rate is not None and sale_rate < rate:
				frappe.throw(_("Compare-at sale pricing is not allowed on gift card products."))


def validate_gift_card_price_updates(
	existing_price_by_key: dict,
	new_rate_by_key: dict,
	overwrite_existing: bool = True,
) -> None:
	"""Enforce no compare-at pricing on gift cards during bulk Item Price upserts."""
	item_codes = {item_code for item_code, _price_list in new_rate_by_key}
	gift_cards = get_gift_card_item_codes(item_codes)
	if not gift_cards:
		return

	pairs = get_compare_at_price_list_pairs()
	if not pairs:
		return

	pair_price_lists = list({price_list for pair in pairs for price_list in pair})
	rate_by_key = get_active_item_price_rates(gift_cards, pair_price_lists)
	for key, row in existing_price_by_key.items():
		if key[0] in gift_cards:
			rate_by_key[key] = flt(row.price_list_rate)
	for key, rate in new_rate_by_key.items():
		if key[0] in gift_cards and (overwrite_existing or key not in existing_price_by_key):
			rate_by_key[key] = flt(rate)

	for item_code in gift_cards:
		for default_list, sale_list in pairs:
			default_rate = rate_by_key.get((item_code, default_list))
			sale_rate = rate_by_key.get((item_code, sale_list))
			if default_rate is not None and sale_rate is not None and flt(sale_rate) < flt(default_rate):
				frappe.throw(_("Compare-at sale pricing is not allowed on gift card products."))


def get_active_item_price_rates(
	item_codes: set[str] | list[str], price_lists: list[str]
) -> dict[tuple[str, str], float]:
	if not item_codes or not price_lists:
		return {}
	today_date = nowdate()
	item_price = frappe.qb.DocType("Item Price")
	rows = (
		frappe.qb.from_(item_price)
		.select(item_price.item_code, item_price.price_list, item_price.price_list_rate)
		.where(
			item_price.item_code.isin(list(item_codes))
			& item_price.price_list.isin(price_lists)
			& (item_price.selling == 1)
			& ((item_price.valid_from.isnull()) | (item_price.valid_from <= today_date))
			& ((item_price.valid_upto.isnull()) | (item_price.valid_upto >= today_date))
		)
		.orderby(item_price.valid_from.isnull())
		.orderby(item_price.valid_from, order=frappe.qb.desc)
		.orderby(item_price.modified, order=frappe.qb.desc)
		.run(as_dict=True)
	)
	rates: dict[tuple[str, str], float] = {}
	for row in rows:
		key = (cstr(row.item_code), cstr(row.price_list))
		rates.setdefault(key, flt(row.price_list_rate))
	return rates


def get_active_item_price_rate(
	item_code: str, price_list: str, *, exclude_name: str | None = None
) -> float | None:
	today_date = nowdate()
	item_price = frappe.qb.DocType("Item Price")
	query = (
		frappe.qb.from_(item_price)
		.select(item_price.price_list_rate)
		.where(
			(item_price.item_code == item_code)
			& (item_price.price_list == price_list)
			& (item_price.selling == 1)
			& ((item_price.valid_from.isnull()) | (item_price.valid_from <= today_date))
			& ((item_price.valid_upto.isnull()) | (item_price.valid_upto >= today_date))
		)
		# PostgreSQL sorts NULL first in descending order, so an undated price would beat a dated one.
		.orderby(item_price.valid_from.isnull())
		.orderby(item_price.valid_from, order=frappe.qb.desc)
		.orderby(item_price.modified, order=frappe.qb.desc)
		.limit(1)
	)
	if exclude_name:
		query = query.where(item_price.name != exclude_name)
	rows = query.run(as_dict=True)
	return flt(rows[0].price_list_rate) if rows else None
