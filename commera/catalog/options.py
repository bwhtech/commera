# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import itertools
import math

import frappe
from erpnext.controllers.item_variant import create_variant
from frappe import _
from frappe.utils import create_batch
from frappe.utils.data import cstr, flt

from commera.catalog.attributes import create_attribute_record, save_missing_swatches
from commera.catalog.option_rules import (
	DEFAULT_OPTION_ATTRIBUTE,
	DEFAULT_OPTION_VALUE,
	DEFAULT_SIZE_VALUE,
	MAX_PRODUCT_OPTIONS,
	SIZE_ATTRIBUTE,
	TITLE_MAX_LENGTH,
	ensure_attribute_exists,
	get_product_name,
	get_variant_title,
	make_unique_abbreviation,
)
from commera.catalog.pricing import (
	add_pricing_comment,
	apply_variant_prices,
	get_selling_price_lists,
	get_size_prices,
	require_variant_pricing_permissions,
	upsert_item_prices,
)
from commera.catalog.swatches import ensure_default_swatch
from commera.catalog.variant_jobs import (
	ASYNC_VARIANT_THRESHOLD,
	enqueue_product_variants,
	hold_sync_variant_lock,
	reserve_variant_job,
	restore_or_release_job,
)
from commera.catalog.variants import get_combination_key, sync_variant_options
from commera.events.plugin_events import add_changed_products
from commera.gift_cards.checkout import is_gift_card_item
from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE
from commera.shipping.item_specs import get_shared_specs, get_shipping_specs, save_package_specs
from commera.storefront.cache import bump_catalog
from commera.taxes.service import copy_template_tax_to_variant

MAX_PRODUCT_VARIANTS = 10_000


def save_product_options_for_template(
	item_template: str | int,
	add: list | str | None = None,
	remove: list | str | None = None,
	option_attribute: str | None = None,
	options: list | str | None = None,
) -> dict:
	from commera.gift_cards.products import get_amounts

	reservation_id, displaced_failed_id, is_reentrant = reserve_variant_job(cstr(item_template))
	mutated = False
	try:
		configurator = get_option_configurator(item_template)

		if options is not None:
			attributes, wanted, switch_to_attribute = get_wanted_options(item_template, configurator, options)
		else:
			attributes, wanted, switch_to_attribute = get_wanted_pairs(
				item_template, configurator, add, remove, option_attribute
			)

		if not wanted:
			frappe.throw(_("Keep at least one variant on sale. A product cannot sell with none."))
		if is_gift_card_item(item_template):
			get_amounts(attributes, wanted.values())

		items_by_key = get_variant_items_by_combination(item_template, attributes)
		new_count = sum(1 for key in wanted if key not in items_by_key)
		listed_codes = set(get_listed_item_codes(configurator.name))
		wanted_existing = {items_by_key[key].name for key in wanted if key in items_by_key}
		added_count = new_count + len(wanted_existing - listed_codes)
		removed_count = len(listed_codes) if switch_to_attribute else len(listed_codes - wanted_existing)
		if added_count > ASYNC_VARIANT_THRESHOLD or removed_count > ASYNC_VARIANT_THRESHOLD:
			return enqueue_product_variants(
				item_template=cstr(item_template),
				configurator_name=configurator.name,
				attributes=attributes,
				wanted=wanted,
				switch_to_attribute=switch_to_attribute,
				total_to_create=new_count,
				mode="options",
				reservation_id=reservation_id,
			)

		mutated = True
		result = set_product_variants(item_template, configurator, attributes, wanted, switch_to_attribute)
		add_changed_products([item_template], "options")
		hold_sync_variant_lock(cstr(item_template), reservation_id)
		return result
	except Exception:
		# Keep the lock until rollback once DB rows changed; validation errors release immediately.
		if not is_reentrant and not mutated:
			restore_or_release_job(cstr(item_template), reservation_id, displaced_failed_id)
		raise


def parse_options(options: list | str | None, variant_count: int | None = None) -> list:
	rows = frappe.parse_json(options) if options else []
	if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
		frappe.throw(_("Options could not be read"))
	if len(rows) > MAX_PRODUCT_OPTIONS:
		frappe.throw(_("A product can have at most {0} options").format(MAX_PRODUCT_OPTIONS))

	parsed = []
	picked = set()
	for row in rows:
		attribute = cstr(row.get("attribute")).strip()
		if row.get("is_new") and attribute and not frappe.db.exists("Item Attribute", attribute):
			frappe.has_permission("Item Attribute", ptype="create", throw=True)
			attribute = create_attribute_record(attribute)["name"]
		if attribute == DEFAULT_OPTION_ATTRIBUTE or not frappe.db.exists("Item Attribute", attribute):
			frappe.throw(_("{0} cannot be an option of a product").format(attribute))
		if attribute.casefold() in picked:
			frappe.throw(_("{0} is picked twice. Pick each option once.").format(attribute))
		picked.add(attribute.casefold())

		values = []
		taken = set()
		for raw_value in row.get("values") if isinstance(row.get("values"), list) else []:
			value = cstr(raw_value).strip()
			if value and value.casefold() not in taken:
				values.append(value)
				taken.add(value.casefold())
		if not values:
			frappe.throw(_("Pick at least one value for {0}").format(attribute))
		parsed.append((attribute, values, row.get("colors")))

	if variant_count is None:
		variant_count = math.prod(len(values) for _attribute, values, _colors in parsed)
	if parsed and variant_count > MAX_PRODUCT_VARIANTS:
		frappe.throw(
			_("These options make {0} variants. A product can have at most {1}.").format(
				variant_count, MAX_PRODUCT_VARIANTS
			)
		)

	resolved = []
	for attribute, values, colors in parsed:
		canonical_values = add_missing_attribute_values(attribute, values)
		if colors:
			save_missing_swatches(attribute, canonical_values, colors)
		resolved.append((attribute, canonical_values))
	return resolved


def get_option_axes(options: list, title_pages: bool) -> list:
	axes = list(options)
	if title_pages:
		axes.insert(0, get_hidden_axis(DEFAULT_OPTION_ATTRIBUTE, DEFAULT_OPTION_VALUE, "STD"))
	if len(axes) == 1 and axes[0][0] != SIZE_ATTRIBUTE:
		axes.append(get_hidden_axis(SIZE_ATTRIBUTE, DEFAULT_SIZE_VALUE, "OS"))
	return axes


def get_hidden_axis(attribute: str, value: str, abbreviation: str) -> tuple:
	ensure_attribute_exists(attribute, value, abbreviation)
	return (attribute, add_missing_attribute_values(attribute, [value]))


def get_wanted_combinations(options: list, axes: list, combinations: list | None) -> dict:
	if combinations is None:
		return {
			get_combination_key(values): values
			for values in itertools.product(*(values for _attribute, values in axes))
		}

	values_by_attribute = {
		attribute: {value.casefold(): value for value in values} for attribute, values in options
	}
	wanted = {}
	for combination in combinations:
		if not isinstance(combination, list) or len(combination) != len(options):
			frappe.throw(_("Combinations could not be read"))
		picked = dict(
			zip(values_by_attribute, (cstr(value).strip().casefold() for value in combination), strict=True)
		)
		values = tuple(
			values_by_attribute[attribute].get(picked[attribute]) if attribute in picked else hidden[0]
			for attribute, hidden in axes
		)
		if None in values:
			frappe.throw(_("Combinations could not be read"))
		wanted.setdefault(get_combination_key(values), values)
	return wanted


def resolve_option_sizes(option_attribute: str, size_attribute: str, option_sizes: list):
	"""Swap what the owner typed for the spelling the Item Attribute already holds."""
	typed_options = [option for option, _sizes in option_sizes]
	typed_sizes = []
	taken = set()
	for _option, sizes in option_sizes:
		for size in sizes:
			if size.casefold() not in taken:
				typed_sizes.append(size)
				taken.add(size.casefold())

	canonical_options = add_missing_attribute_values(option_attribute, typed_options)
	canonical_sizes = add_missing_attribute_values(size_attribute, typed_sizes)
	size_by_typed = dict(zip(typed_sizes, canonical_sizes, strict=True))

	return [
		(canonical_options[index], [size_by_typed[size] for size in sizes])
		for index, (_option, sizes) in enumerate(option_sizes)
	]


def add_missing_attribute_values(attribute: str, values: list):
	"""Let the owner type a new colour without visiting the Item Attribute form. ERPNext compares attribute
	values case-insensitively, so "red" beside "Red" appends a duplicate."""
	attribute_doc = frappe.get_doc("Item Attribute", attribute)
	canonical_by_key = {
		cstr(row.attribute_value).casefold(): cstr(row.attribute_value)
		for row in attribute_doc.item_attribute_values
	}

	resolved = []
	taken = {cstr(row.abbr).casefold() for row in attribute_doc.item_attribute_values}
	added = False
	for value in values:
		canonical = canonical_by_key.get(cstr(value).casefold())
		if canonical:
			resolved.append(canonical)
			continue

		abbreviation = make_unique_abbreviation(value, taken)
		taken.add(abbreviation.casefold())
		canonical_by_key[cstr(value).casefold()] = value
		attribute_doc.append("item_attribute_values", {"attribute_value": value, "abbr": abbreviation})
		resolved.append(value)
		added = True

	if added:
		attribute_doc.save()
		for value in resolved:
			ensure_default_swatch(attribute_doc.name, value)

	return resolved


def get_option_configurator(item_template: str | int) -> dict:
	if not frappe.db.get_value("Item", item_template, "has_variants"):
		frappe.throw(
			_("Product {0} is a single item without variants, so it has no options to edit").format(
				item_template
			)
		)

	configurator = frappe.db.get_value(
		"Style Attribute Configurator",
		{"item_template": item_template},
		["name", "item_attribute"],
		as_dict=True,
	)
	if not configurator:
		frappe.throw(_("Product {0} has no options to edit").format(item_template))
	return configurator


def get_wanted_options(item_template: str | int, configurator: dict, options: list | str) -> tuple:
	from commera.catalog.products import check_option_names_fit

	options = parse_options(options)
	if not options:
		frappe.throw(_("Keep at least one option. A product cannot sell with none."))

	page_attribute = configurator.item_attribute
	first_attribute, first_values = options[0]
	current_options = get_current_options(page_attribute, get_listed_item_codes(configurator.name))
	keeps_title_pages = (
		page_attribute == DEFAULT_OPTION_ATTRIBUTE
		and bool(current_options)
		and current_options[0][0] == first_attribute
	)
	switching = page_attribute == DEFAULT_OPTION_ATTRIBUTE and not keeps_title_pages
	if not switching and not keeps_title_pages and first_attribute != page_attribute:
		frappe.throw(
			_("{0} makes the pages of this product, so it stays the first option").format(page_attribute)
		)

	check_option_names_fit(
		item_template, first_attribute if switching else None, [] if keeps_title_pages else first_values
	)
	if switching:
		validate_option_attribute_switch(item_template, configurator, first_attribute)

	axes = get_option_axes(options, title_pages=keeps_title_pages)
	wanted = get_wanted_combinations(options, axes, None)
	return [attribute for attribute, _values in axes], wanted, (first_attribute if switching else None)


def get_wanted_pairs(
	item_template: str | int, configurator: dict, add, remove, option_attribute: str | None
) -> tuple:
	from commera.catalog.products import check_option_names_fit

	option_attribute = cstr(option_attribute).strip()
	switching = bool(option_attribute and option_attribute != configurator.item_attribute)
	add_rows = parse_option_size_pairs(add)
	check_option_names_fit(
		item_template, option_attribute if switching else None, {option for option, _size in add_rows}
	)
	if switching and option_attribute == SIZE_ATTRIBUTE:
		frappe.throw(_("{0} cannot be an option of a product").format(option_attribute))
	if switching:
		validate_option_attribute_switch(item_template, configurator, option_attribute)

	target_attribute = option_attribute if switching else configurator.item_attribute
	template_attributes = [
		*get_template_attributes(item_template),
		*([option_attribute] if switching else []),
	]
	if not has_editable_options(template_attributes, target_attribute):
		frappe.throw(
			_(
				"The options of product {0} come from its item attributes in ERPNext, so change them there"
			).format(item_template)
		)

	remove_keys = {get_combination_key(pair) for pair in parse_option_size_pairs(remove)}
	if not add_rows and not remove_keys:
		frappe.throw(_("Nothing to change"))

	attributes = [target_attribute, SIZE_ATTRIBUTE]
	sizes_by_option = {}
	for option, size in add_rows:
		sizes_by_option.setdefault(option, []).append(size)
	option_sizes = (
		resolve_option_sizes(attributes[0], SIZE_ATTRIBUTE, list(sizes_by_option.items()))
		if sizes_by_option
		else []
	)

	listed = {} if switching else get_listed_combinations(item_template, configurator.name, attributes)
	wanted = {key: values for key, values in listed.items() if key not in remove_keys}
	for option, sizes in option_sizes:
		for size in sizes:
			wanted.setdefault(get_combination_key((option, size)), (option, size))
	return attributes, wanted, (option_attribute if switching else None)


def set_product_variants(
	item_template: str | int,
	configurator: dict,
	attributes: list,
	wanted: dict,
	switch_to_attribute: str | None = None,
	*,
	price: float | str | None = None,
	sale_price: float | str | None = None,
	mode: str = "options",
	on_item_progress=None,
	on_pricing_progress=None,
	on_page_progress=None,
	commit_chunk_size: int = 0,
	allow_background_pricing: bool = True,
) -> dict:
	from commera.gift_cards.products import price_added_amounts

	if not wanted:
		frappe.throw(_("Keep at least one variant on sale. A product cannot sell with none."))

	listed_codes_by_page_key = get_listed_item_codes_by_page_key(configurator.name)
	existing_listed_codes = {code for codes in listed_codes_by_page_key.values() for code in codes}
	enabled_codes = set(
		frappe.get_all("Item", filters={"variant_of": item_template, "disabled": 0}, pluck="name")
	)

	add_template_attributes(item_template, attributes)
	items_by_key = get_variant_items_by_combination(item_template, attributes)
	item_code_by_key = {key: items_by_key[key].name for key in wanted if key in items_by_key}
	wanted_existing_codes = set(item_code_by_key.values())

	created_codes = add_variant_items(
		item_template,
		attributes,
		wanted,
		item_code_by_key,
		on_progress=on_item_progress,
		commit_chunk_size=commit_chunk_size,
	)

	# Price and copy specs before syncing pages so retries after a mid-job crash finish unpriced items.
	added_entries = [
		(values, item_code_by_key[key])
		for key, values in wanted.items()
		if item_code_by_key[key] not in existing_listed_codes
	]
	if mode == "create":
		if flt(price) > 0 or flt(sale_price) > 0:
			apply_variant_prices(
				item_template,
				default_rate=price,
				sale_rate=sale_price,
				item_codes=list(item_code_by_key.values()),
				allow_background=allow_background_pricing,
				commit_in_chunks=bool(commit_chunk_size),
				on_progress=on_pricing_progress,
			)
	elif is_gift_card_item(item_template):
		price_added_amounts(
			item_template,
			attributes,
			added_entries,
			allow_background=allow_background_pricing,
			commit_in_chunks=bool(commit_chunk_size),
			on_progress=on_pricing_progress,
		)
	else:
		price_new_variants(
			item_template,
			added_entries,
			listed_codes_by_page_key,
			allow_background=allow_background_pricing,
			commit_in_chunks=bool(commit_chunk_size),
			on_progress=on_pricing_progress,
		)
		if added_entries and existing_listed_codes:
			save_package_specs(
				[code for _values, code in added_entries],
				get_shared_specs(list(get_shipping_specs(list(existing_listed_codes)).values())),
			)

	if switch_to_attribute and configurator.item_attribute != switch_to_attribute:
		switch_option_attribute(item_template, configurator, switch_to_attribute)

	restored_codes = [code for code in wanted_existing_codes if code not in enabled_codes]
	for chunk in create_batch(restored_codes, IN_CLAUSE_CHUNK_SIZE):
		frappe.db.set_value("Item", {"name": ["in", chunk]}, "disabled", 0)

	# Disable removed items right before page sync so retries converge cleanly.
	wanted_item_codes = set(item_code_by_key.values())
	disabled_codes = [code for code in enabled_codes if code not in wanted_item_codes]
	for chunk in create_batch(disabled_codes, IN_CLAUSE_CHUNK_SIZE):
		frappe.db.set_value("Item", {"name": ["in", chunk]}, "disabled", 1)

	sync_variant_options(
		configurator.name,
		item_template,
		attributes,
		wanted,
		item_code_by_key,
		on_progress=on_page_progress,
		commit_chunk_size=commit_chunk_size,
	)

	if switch_to_attribute or disabled_codes or restored_codes:
		bump_catalog()

	return {
		"created": len(created_codes),
		"disabled": len(disabled_codes),
		"restored": len(restored_codes),
	}


def add_variant_items(
	item_template: str | int,
	attributes: list,
	wanted: dict,
	item_code_by_key: dict,
	*,
	on_progress=None,
	commit_chunk_size: int = 0,
) -> list:
	from commera.gift_cards.products import set_up_added_amount

	title = frappe.db.get_value("Item", item_template, "item_name")
	is_gift_card = is_gift_card_item(item_template)
	missing = [(key, values) for key, values in wanted.items() if key not in item_code_by_key]
	total = len(missing)
	created_codes = []
	for index, (key, values) in enumerate(missing, start=1):
		variant_item = create_variant(item_template, dict(zip(attributes, values, strict=True)))
		copy_template_tax_to_variant(item_template, variant_item)
		if is_gift_card:
			set_up_added_amount(item_template, variant_item)
		variant_item.item_name = get_variant_title(title, values)
		fit_variant_names(variant_item, item_template, title)
		variant_item.insert()
		item_code_by_key[key] = variant_item.name
		created_codes.append(variant_item.name)
		if commit_chunk_size and (index % commit_chunk_size == 0 or index == total):
			# nosemgrep: frappe-manual-commit  # job only — flush completed chunk before emitting progress
			frappe.db.commit()
			if on_progress:
				on_progress(index, total)
		elif not commit_chunk_size and on_progress and index == total:
			on_progress(index, total)
	return created_codes


def get_variant_values(item_codes: list) -> dict:
	values_by_item = {}
	for chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Item Variant Attribute",
			filters={"parenttype": "Item", "parent": ["in", chunk]},
			fields=["parent", "attribute", "attribute_value"],
			order_by="idx asc",
		):
			values_by_item.setdefault(row.parent, {})[row.attribute] = cstr(row.attribute_value)
	return values_by_item


def get_current_options(page_attribute: str, item_codes: list, values_by_item: dict | None = None) -> list:
	if values_by_item is None:
		values_by_item = get_variant_values(item_codes)

	values_by_attribute = {}
	for item_code in item_codes:
		for attribute, value in values_by_item.get(item_code, {}).items():
			if attribute == DEFAULT_OPTION_ATTRIBUTE:
				continue
			values = values_by_attribute.setdefault(attribute, [])
			if value not in values:
				values.append(value)

	if page_attribute != SIZE_ATTRIBUTE and values_by_attribute.get(SIZE_ATTRIBUTE) == [DEFAULT_SIZE_VALUE]:
		del values_by_attribute[SIZE_ATTRIBUTE]
	return sorted(values_by_attribute.items(), key=lambda option: option[0] != page_attribute)


def add_template_attributes(item_template: str | int, attributes: list) -> None:
	template = frappe.get_doc("Item", item_template)
	missing = [
		attribute
		for attribute in attributes
		if attribute not in {row.attribute for row in template.attributes}
	]
	if not missing:
		return
	for attribute in missing:
		template.append("attributes", {"attribute": attribute})
	template.flags.dont_update_variants = True
	template.save()


def get_template_attributes(item_template: str | int) -> list:
	return frappe.get_all(
		"Item Variant Attribute",
		filters={"parent": item_template, "parenttype": "Item"},
		pluck="attribute",
		order_by="idx asc",
	)


def has_editable_options(template_attributes: list, option_attribute: str) -> bool:
	attributes = set(template_attributes)
	editable = {option_attribute, SIZE_ATTRIBUTE}
	return option_attribute != SIZE_ATTRIBUTE and editable <= attributes <= editable | {
		DEFAULT_OPTION_ATTRIBUTE
	}


def validate_option_attribute_switch(
	item_template: str | int, configurator: dict, option_attribute: str
) -> None:
	if configurator.item_attribute != DEFAULT_OPTION_ATTRIBUTE:
		frappe.throw(
			_("Product {0} already varies by {1}, so its options are edited, not replaced").format(
				item_template, configurator.item_attribute
			)
		)
	if option_attribute == DEFAULT_OPTION_ATTRIBUTE or not frappe.db.exists(
		"Item Attribute", option_attribute
	):
		frappe.throw(_("{0} cannot be an option of a product").format(option_attribute))


def switch_option_attribute(item_template: str | int, configurator: dict, option_attribute: str) -> None:
	validate_option_attribute_switch(item_template, configurator, option_attribute)
	add_template_attributes(item_template, [option_attribute])
	frappe.db.set_value("Style Attribute Configurator", configurator.name, "item_attribute", option_attribute)
	configurator.item_attribute = option_attribute


def fit_variant_names(size_item, item_template: str, title: str):
	if len(size_item.item_code) > TITLE_MAX_LENGTH:
		suffix = size_item.item_code[len(item_template) :]
		stem = item_template[: TITLE_MAX_LENGTH - len(suffix)]
		size_item.item_code = stem + suffix
		if frappe.db.exists("Item", size_item.item_code):
			unique = f"-{frappe.generate_hash(length=4).upper()}"
			size_item.item_code = stem[: -len(unique)] + unique + suffix


def parse_option_size_pairs(pairs: list | str | None) -> list:
	rows = frappe.parse_json(pairs) if pairs else []
	if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
		frappe.throw(_("Colours and sizes could not be read"))

	parsed = []
	for row in rows:
		option, size = cstr(row.get("option")).strip(), cstr(row.get("size")).strip()
		if not option or not size:
			frappe.throw(_("Each variant needs both an option and a size"))
		parsed.append((option, size))
	return parsed


def get_variant_items_by_combination(item_template: str | int, attributes: list) -> dict:
	items = frappe.get_all("Item", filters={"variant_of": item_template}, fields=["name", "disabled"])
	values_by_item = get_variant_values([item.name for item in items])
	placeholder = (
		{DEFAULT_OPTION_ATTRIBUTE: DEFAULT_OPTION_VALUE} if DEFAULT_OPTION_ATTRIBUTE in attributes else {}
	)

	items_by_key = {}
	for item in sorted(items, key=lambda item: not item.disabled):
		values = {**placeholder, **values_by_item.get(item.name, {})}
		if set(values) == set(attributes):
			item.combination = tuple(values[attribute] for attribute in attributes)
			items_by_key[get_combination_key(item.combination)] = item
	return items_by_key


def get_listed_item_codes_by_page_key(configurator: str) -> dict:
	pages = frappe.get_all(
		"Style Attribute Variant",
		filters={"configurator": configurator},
		fields=["name", "attribute_value"],
	)
	page_key_by_name = {page.name: cstr(page.attribute_value).casefold() for page in pages}
	codes_by_page_key = {key: [] for key in page_key_by_name.values()}
	for page_chunk in create_batch([page.name for page in pages], IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Color Size Item",
			filters={"parenttype": "Style Attribute Variant", "parent": ["in", page_chunk]},
			fields=["parent", "item_code"],
			order_by="idx asc",
		):
			if row.item_code:
				codes_by_page_key[page_key_by_name[row.parent]].append(row.item_code)
	return codes_by_page_key


def get_listed_item_codes_by_page(configurator: str) -> dict:
	pages = frappe.get_all("Style Attribute Variant", filters={"configurator": configurator}, pluck="name")
	codes_by_page = {page: [] for page in pages}
	for page_chunk in create_batch(pages, IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			"Color Size Item",
			filters={"parenttype": "Style Attribute Variant", "parent": ["in", page_chunk]},
			fields=["parent", "item_code"],
			order_by="idx asc",
		):
			if row.item_code:
				codes_by_page[row.parent].append(row.item_code)
	return codes_by_page


def get_listed_item_codes(configurator: str) -> list:
	return [code for codes in get_listed_item_codes_by_page(configurator).values() for code in codes]


def get_listed_combinations(item_template: str | int, configurator: str, attributes: list) -> dict:
	listed_codes = set(get_listed_item_codes(configurator))
	return {
		key: item.combination
		for key, item in get_variant_items_by_combination(item_template, attributes).items()
		if item.name in listed_codes
	}


def sort_by_size_order(rows: list, get_size) -> list:
	"""Sizes in the Size attribute's own order (S, M, L), not the order their items were made in. A
	size the attribute does not list keeps its place after the listed ones."""
	size_rank = {
		cstr(value).casefold(): rank
		for rank, value in enumerate(
			frappe.get_all(
				"Item Attribute Value",
				filters={"parent": SIZE_ATTRIBUTE},
				order_by="idx asc",
				pluck="attribute_value",
			)
		)
	}
	return sorted(rows, key=lambda row: size_rank.get(cstr(get_size(row)).casefold(), len(size_rank)))


def price_new_variants(
	item_template: str | int,
	added_entries: list,
	listed_codes_by_page_key: dict,
	*,
	allow_background: bool = True,
	commit_in_chunks: bool = False,
	on_progress=None,
) -> None:
	if not added_entries:
		return

	prices = get_size_prices([code for codes in listed_codes_by_page_key.values() for code in codes])
	if not prices:
		return

	default_price_list, sale_price_list = get_selling_price_lists()
	product_price = next(iter(prices.values()), {})
	rate_by_key = {}
	for values, item_code in added_entries:
		page_key = cstr(values[0]).casefold()
		page_price = next(
			(prices[code] for code in listed_codes_by_page_key.get(page_key, []) if code in prices),
			product_price,
		)
		default_rate = get_copyable_compare_at(page_price)
		sale_rate = page_price.get("sale_rate")
		if flt(default_rate) > 0:
			rate_by_key[(item_code, default_price_list)] = flt(default_rate)
		if flt(sale_rate) > 0:
			rate_by_key[(item_code, sale_price_list)] = flt(sale_rate)

	if not rate_by_key:
		return

	require_variant_pricing_permissions(cstr(item_template))
	counts = upsert_item_prices(
		rate_by_key,
		item_template=cstr(item_template),
		overwrite_existing=False,
		allow_background=allow_background,
		commit_in_chunks=commit_in_chunks,
		on_progress=on_progress,
	)
	add_pricing_comment(cstr(item_template), counts)


def get_copyable_compare_at(size_price: dict) -> float | None:
	compare_at, price = size_price.get("default_rate"), size_price.get("sale_rate")
	if compare_at and price and compare_at < price:
		return None
	return compare_at


def update_variant_display_name(variant_name: str, display_name: str) -> None:
	variant = frappe.get_doc("Style Attribute Variant", variant_name)
	variant.display_name = display_name
	variant.save()


def rename_product_options(item_template: str, previous_title: str, title: str) -> None:
	for option in frappe.get_all(
		"Style Attribute Variant",
		filters={"item_style": item_template},
		fields=["name", "attribute_value", "display_name"],
	):
		if option.display_name in (previous_title, get_product_name(previous_title, option.attribute_value)):
			update_variant_display_name(option.name, get_product_name(title, option.attribute_value))
