"""Settings → Taxes and Product → Tax. Existing shared templates are read-only here.
Changes to the company's GST registration and addresses require ERP write access."""

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from commera.cart_taxes import count_store_tax_rules
from commera.storefront_cache import get_epoch_cached
from commera.taxes.regional import india
from commera.utils import get_store_company, get_store_currency

SETTINGS_DOCTYPE = "Commera Settings"
SALES_TEMPLATE = "Sales Taxes and Charges Template"
ITEM_TEMPLATE = "Item Tax Template"
INVOICE_FORMATS = ("Commera Invoice", "GST Tax Invoice")
PRICE_BASIS = ("", "Yes", "No")
SAMPLE_RATE = 18.0


# Store status


def is_taxes_opted_in() -> bool:
	return bool(cint(frappe.db.get_single_value(SETTINGS_DOCTYPE, "taxes_enabled")))


def get_tax_status(company: str | None = None) -> str:
	"""off: no tax. regional: India Compliance charges GST. store_rate: the Settings → Taxes rate.
	erp_rules: Tax Rules or market templates set up in ERP decide."""
	company = company or get_store_company()
	if not company:
		return "off"
	if india.is_gst_registered(company):
		return "regional"
	if is_taxes_opted_in() and frappe.db.get_single_value(SETTINGS_DOCTYPE, "default_tax_template"):
		return "store_rate"
	if count_store_tax_rules(company) or has_market_taxes(company):
		return "erp_rules"
	return "off"


def has_market_taxes(company: str) -> bool:
	"""A secondary market taxes with its own template, else with the company default."""
	if not frappe.db.exists("Commera Market", {"enabled": 1}):
		return False
	if frappe.db.exists("Commera Market", {"enabled": 1, "tax_template": ["is", "set"]}):
		return True
	return bool(frappe.db.exists(SALES_TEMPLATE, {"company": company, "is_default": 1, "disabled": 0}))


def is_store_tax_enabled(company: str | None = None) -> bool:
	return get_tax_status(company) != "off"


def get_effective_template(company: str) -> str | None:
	"""The template the primary market charges with, as far as it is known without an address."""
	if india.is_gst_registered(company):
		templates = india_templates(company)
		return templates[0] if templates else None
	if not is_taxes_opted_in():
		return None
	return frappe.db.get_single_value(SETTINGS_DOCTYPE, "default_tax_template") or None


def india_templates(company: str) -> list[str]:
	categories = frappe.get_all(
		"Tax Category",
		filters={"is_india_compliance_default": 1, "is_reverse_charge": 0, "disabled": 0},
		pluck="name",
	)
	if not categories:
		return []
	return frappe.get_all(
		SALES_TEMPLATE,
		filters={"company": company, "tax_category": ["in", categories], "disabled": 0},
		pluck="name",
		order_by="name asc",
	)


def get_template_rows(template: str | None) -> list:
	if not template:
		return []
	return frappe.get_all(
		"Sales Taxes and Charges",
		filters={"parenttype": SALES_TEMPLATE, "parent": template},
		fields=["charge_type", "rate", "included_in_print_rate"],
		order_by="idx asc",
	)


def are_prices_tax_inclusive(company: str | None = None) -> bool:
	"""What the storefront tells shoppers. Cached, as product pages ask on every render."""
	company = company or get_store_company()
	if not company:
		return False
	return bool(
		get_epoch_cached(
			"store_tax_inclusive",
			(company,),
			("prices", "shop"),
			lambda: int(read_prices_tax_inclusive(company)),
			ttl=300,
		)
	)


def read_prices_tax_inclusive(company: str) -> bool:
	if not is_store_tax_enabled(company):
		return False
	setting = frappe.db.get_single_value(SETTINGS_DOCTYPE, "prices_include_tax")
	if setting:
		return setting == "Yes"
	rows = [row for row in get_template_rows(get_effective_template(company)) if row.charge_type != "Actual"]
	return bool(rows) and all(cint(row.included_in_print_rate) for row in rows)


def get_store_tax_context() -> dict:
	"""Storefront and checkout copy. Exposed to Jinja, and cached as product pages ask on every render."""
	company = get_store_company()
	if not company:
		status, is_india = "off", False
	else:
		status, is_india = get_epoch_cached(
			"store_tax_status",
			(company,),
			("prices", "shop"),
			lambda: [get_tax_status(company), india.is_indian_company(company)],
			ttl=300,
		)
	return {
		"taxes_enabled": status != "off",
		"prices_include_tax": are_prices_tax_inclusive(company),
		"is_india_gst": status == "regional",
		"tax_label": _("GST") if status == "regional" else _("Tax"),
		"tax_id_label": _("GSTIN") if is_india else _("Tax ID"),
	}


# Settings → Taxes


def get_erp_links(company: str | None, status: str) -> dict:
	is_india = bool(company and india.is_installed() and india.is_indian_company(company))
	return {
		"add_tax_rate": "/app/item-tax-template/new"
		if status == "regional"
		else "/app/sales-taxes-and-charges-template/new",
		"manage_taxes": "/app/gst-india" if is_india else "/app/sales-taxes-and-charges-template",
		"tax_templates": "/app/sales-taxes-and-charges-template",
		"item_tax_templates": "/app/item-tax-template",
	}


def get_tax_settings() -> dict:
	company = get_store_company()
	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	abbr = frappe.get_cached_value("Company", company, "abbr") if company else ""
	status = get_tax_status(company)
	effective = get_effective_template(company) if company else None
	rows = [row for row in get_template_rows(effective) if row.charge_type != "Actual"]
	sample_rate = sum(flt(row.rate) for row in rows if flt(row.rate) > 0) or SAMPLE_RATE
	return {
		"company": company or "",
		"company_abbr": abbr or "",
		"country": frappe.get_cached_value("Company", company, "country") if company else "",
		"currency": get_store_currency() or "",
		"status": status,
		"taxes_enabled": bool(cint(settings.get("taxes_enabled"))),
		"default_tax_template": settings.get("default_tax_template") or "",
		"default_item_tax_template": settings.get("default_item_tax_template") or "",
		"gst_templates": india_templates(company)
		if company and india.is_installed() and india.is_indian_company(company)
		else [],
		"tax_rate_options": get_sales_template_options(company, abbr) if company else [],
		"item_tax_template_options": get_item_template_options(company, abbr) if company else [],
		"prices_include_tax": settings.get("prices_include_tax") or "",
		"templates_include_tax": bool(rows) and all(cint(row.included_in_print_rate) for row in rows),
		"can_set_price_basis": bool(effective)
		and not any(row.charge_type == "Actual" for row in get_template_rows(effective)),
		"price_basis_preview": get_price_basis_preview(sample_rate),
		"erp_links": get_erp_links(company, status),
		"invoice_format": settings.get("print_format") or "Commera Invoice",
		"invoice_format_options": get_invoice_format_options(),
		"india_compliance_installed": india.is_installed(),
		"india": india.get_registration(company) if company else None,
	}


def get_sales_template_options(company: str, abbr: str | None) -> list[dict]:
	templates = frappe.get_all(
		SALES_TEMPLATE,
		filters={"company": company, "disabled": 0},
		fields=["name", "title"],
		order_by="title asc",
	)
	options = []
	for template in templates:
		rows = get_template_rows(template.name)
		rate = sum(flt(row.rate) for row in rows if flt(row.rate) > 0)
		options.append(
			{
				"value": template.name,
				"label": format_rate_label(strip_company_suffix(template.title or template.name, abbr), rate),
				"rate": rate,
				"has_fixed_amount": any(row.charge_type == "Actual" for row in rows),
			}
		)
	return options


def get_price_basis_preview(rate: float) -> dict:
	"""The store's sample price read both ways, so the merchant sees what a change does."""
	price = get_sample_price()
	currency_precision = 2
	included_tax = flt(price - price / (1 + rate / 100), currency_precision)
	added_tax = flt(price * rate / 100, currency_precision)
	return {
		"item": price_item_label(),
		"price": price,
		"rate": rate,
		"included": {
			"net": flt(price - included_tax, currency_precision),
			"tax": included_tax,
			"total": price,
		},
		"added": {"net": price, "tax": added_tax, "total": flt(price + added_tax, currency_precision)},
	}


def get_sample_price() -> float:
	price_list = frappe.db.get_single_value(SETTINGS_DOCTYPE, "default_price_list")
	rate = price_list and frappe.db.get_value(
		"Item Price", {"price_list": price_list, "selling": 1}, "price_list_rate", order_by="modified desc"
	)
	return flt(rate) or 1000.0


def price_item_label() -> str | None:
	price_list = frappe.db.get_single_value(SETTINGS_DOCTYPE, "default_price_list")
	if not price_list:
		return None
	return frappe.db.get_value(
		"Item Price", {"price_list": price_list, "selling": 1}, "item_name", order_by="modified desc"
	)


def get_invoice_format_options() -> list[dict]:
	formats = frappe.get_all(
		"Print Format", filters={"doc_type": "Sales Invoice", "disabled": 0}, pluck="name", order_by="name"
	)
	ordered = [name for name in INVOICE_FORMATS if name in formats]
	ordered += [name for name in formats if name not in INVOICE_FORMATS]
	labels = {"Commera Invoice": _("Commera Invoice (branded)"), "GST Tax Invoice": _("GST Tax Invoice")}
	return [{"value": name, "label": labels.get(name, name)} for name in ordered]


def save_tax_settings(values: dict) -> dict:
	company = get_store_company()
	if not company:
		frappe.throw(_("Set a business in General settings first."))
	settings = frappe.get_doc(SETTINGS_DOCTYPE)
	changes = {}
	if "taxes_enabled" in values:
		changes["taxes_enabled"] = cint(values["taxes_enabled"])
	if "default_tax_template" in values:
		template = cstr(values["default_tax_template"]).strip() or None
		if template and india.is_gst_registered(company):
			frappe.throw(_("GST is charged automatically while you are registered for GST."))
		changes["default_tax_template"] = template
		if template and "taxes_enabled" not in values:
			changes["taxes_enabled"] = 1
	if "default_item_tax_template" in values:
		item_template = cstr(values["default_item_tax_template"]).strip() or None
		if item_template and not frappe.db.exists(
			ITEM_TEMPLATE, {"name": item_template, "company": company, "disabled": 0}
		):
			frappe.throw(_("Choose an active tax rate of your store."))
		changes["default_item_tax_template"] = item_template
		if item_template and "taxes_enabled" not in values and not india.is_gst_registered(company):
			changes["taxes_enabled"] = 1
	if "prices_include_tax" in values:
		basis = cstr(values["prices_include_tax"]).strip()
		if basis not in PRICE_BASIS:
			frappe.throw(_("Choose whether prices include tax."))
		changes["prices_include_tax"] = basis
	if "invoice_format" in values:
		layout = cstr(values["invoice_format"]).strip() or "Commera Invoice"
		if not frappe.db.exists("Print Format", {"name": layout, "doc_type": "Sales Invoice", "disabled": 0}):
			frappe.throw(_("Choose an active invoice layout."))
		changes["print_format"] = layout
	india_values = {
		key: values[key] for key in ("gst_status", "gstin", "gst_address", "company_address") if key in values
	}
	if india_values:
		if not india.is_installed() or not india.is_indian_company(company):
			frappe.throw(_("GST registration is only for stores in India with India Compliance."))
		india.check_registration_permission(company)
	changes = {
		key: value
		for key, value in changes.items()
		if (cint(settings.get(key)) if key == "taxes_enabled" else (settings.get(key) or None))
		!= (cint(value) if key == "taxes_enabled" else (value or None))
	}
	if changes:
		settings.update(changes)
		settings.save()
	if india_values:
		india.save_registration(company, india_values)
	bump_tax_caches()
	return get_tax_settings()


def get_new_store_tax_defaults(company: str) -> dict:
	return {"taxes_enabled": 1, "default_item_tax_template": india.get_nil_rated_template(company)}


def add_new_store_tax_defaults(company: str):
	save_tax_settings(get_new_store_tax_defaults(company))


def bump_tax_caches():
	from commera.localization.markets import clear_market_cache
	from commera.storefront_cache import bump_prices_and_shop

	clear_market_cache()
	bump_prices_and_shop()


# Labels


def strip_company_suffix(name: str | None, abbr: str | None) -> str:
	text = cstr(name).strip()
	return text[: -(len(abbr) + 3)].strip() if abbr and text.endswith(f" - {abbr}") else text


def format_rate(rate: float) -> str:
	return f"{flt(rate):g}%"


def format_rate_label(title: str, rate: float) -> str:
	return f"{title} ({format_rate(rate)})" if rate > 0 and format_rate(rate) not in title else title


def format_item_tax_label(title: str, rate: float, treatment: str | None, abbr: str | None) -> str:
	clean = strip_company_suffix(title, abbr)
	labels = {
		"exempted": _("Tax-free (exempt)"),
		"nil-rated": _("0% (nil-rated)"),
		"non-gst": _("Not taxed (non-GST)"),
	}
	key = cstr(treatment or clean).casefold()
	return labels.get(key) or format_rate_label(clean, rate)


# Product → Tax


def get_item_template_options(company: str | None, abbr: str | None = None) -> list[dict]:
	if not company:
		return []
	if abbr is None:
		abbr = frappe.get_cached_value("Company", company, "abbr") or ""
	meta = frappe.get_meta(ITEM_TEMPLATE)
	fields = ["name", "title", *(field for field in ("gst_treatment", "gst_rate") if meta.has_field(field))]
	templates = frappe.get_all(
		ITEM_TEMPLATE, filters={"company": company, "disabled": 0}, fields=fields, order_by="title"
	)
	detail_rates = get_item_template_rates([row.name for row in templates])
	rates = []
	for row in templates:
		rate = (
			flt(row.get("gst_rate")) if row.get("gst_rate") is not None else detail_rates.get(row.name, 0.0)
		)
		label = format_item_tax_label(row.title or row.name, rate, row.get("gst_treatment"), abbr)
		rates.append({"value": row.name, "label": label, "rate": rate})
	rates.sort(key=lambda row: (row["rate"] == 0, row["rate"], row["label"]))
	return rates


def get_product_tax_options(hint: str | None = None) -> dict:
	company = get_store_company()
	abbr = frappe.get_cached_value("Company", company, "abbr") if company else ""
	rates = get_item_template_options(company, abbr)
	show_hsn = is_hsn_shown(company)
	return {
		"rates": rates,
		"show_hsn": show_hsn,
		"hsn_required": india.is_hsn_required(company),
		"hsn_suggestions": india.get_suggested_hsns(hint) if show_hsn else [],
		"prices_include_tax": are_prices_tax_inclusive(company),
		"taxes_enabled": is_store_tax_enabled(company),
	}


def is_hsn_shown(company: str | None = None) -> bool:
	company = company or get_store_company()
	return india.is_gst_registered(company) or india.is_hsn_required(company)


def get_item_template_rates(names: list[str]) -> dict[str, float]:
	if not names:
		return {}
	rates: dict[str, float] = {}
	for row in frappe.get_all(
		"Item Tax Template Detail", filters={"parent": ["in", names]}, fields=["parent", "tax_rate"]
	):
		rates[row.parent] = max(rates.get(row.parent, 0.0), flt(row.tax_rate))
	return rates


def read_product_tax(item: str, item_group: str | None, title: str | None = None) -> dict:
	"""The product's own rate, the category rate it inherits otherwise, and its HSN / SAC code."""
	company = get_store_company()
	own = get_base_tax_row(
		frappe.get_all("Item Tax", filters={"parenttype": "Item", "parent": item}, fields=["*"]), company
	)
	inherited, inherited_from = get_category_tax(item_group, company)
	hsn = {"gst_hsn_code": "", "gst_hsn_label": "", "hsn_source": "", "suggested_hsn": None}
	if india.is_installed() and frappe.get_meta("Item").has_field("gst_hsn_code"):
		code = cstr(frappe.db.get_value("Item", item, "gst_hsn_code"))
		category_code = india.get_category_hsn(item_group)
		title_code = india.get_title_hsn(title, item_group)
		source = (
			"category"
			if code and code == category_code
			else "suggested"
			if code and code == title_code
			else "product"
		)
		hsn = {
			"gst_hsn_code": code,
			"gst_hsn_label": india.get_hsn_label(code),
			"hsn_source": source if code else "",
			"suggested_hsn": None
			if code
			else {"code": title_code, "label": india.get_hsn_label(title_code)}
			if title_code
			else None,
		}
	return {
		"tax_template": own.item_tax_template if own else "",
		"inherited_tax_template": inherited or "",
		"inherited_from": inherited_from or "",
		**hsn,
	}


def get_category_tax(item_group: str | None, company: str | None) -> tuple[str | None, str | None]:
	while item_group:
		rows = frappe.get_all(
			"Item Tax", filters={"parenttype": "Item Group", "parent": item_group}, fields=["*"]
		)
		if row := get_base_tax_row(rows, company):
			return row.item_tax_template, item_group
		item_group = frappe.get_cached_value("Item Group", item_group, "parent_item_group")
	return None, None


def get_base_tax_row(rows, company: str | None):
	"""The row Commera manages: the company's template with no tax category, date or net-rate limits.
	Rows with any of those are ERP exceptions and stay as they are."""
	candidates = [row for row in rows if is_base_row(row) and row.item_tax_template]
	if not candidates or not company:
		return None
	companies = dict(
		frappe.get_all(
			ITEM_TEMPLATE,
			filters={"name": ["in", [row.item_tax_template for row in candidates]]},
			fields=["name", "company"],
			as_list=True,
		)
	)
	return next((row for row in candidates if companies.get(row.item_tax_template) == company), None)


def is_base_row(row) -> bool:
	return not (
		row.get("tax_category")
		or row.get("valid_from")
		or flt(row.get("minimum_net_rate"))
		or flt(row.get("maximum_net_rate"))
	)


def set_new_product_tax(item_doc):
	"""Apply the default product tax template to a new product only when taxes are opted in."""
	company = get_store_company()
	if not company or not (india.is_gst_registered(company) or is_taxes_opted_in()):
		return
	template = frappe.db.get_single_value(SETTINGS_DOCTYPE, "default_item_tax_template")
	if not template or not frappe.db.exists(
		ITEM_TEMPLATE, {"name": template, "company": company, "disabled": 0}
	):
		return
	if not get_base_tax_row(item_doc.get("taxes") or [], company):
		item_doc.append("taxes", {"item_tax_template": template})


def copy_template_tax_to_variant(template_name: str, variant_doc):
	"""Copy the template's base tax row onto a new variant when Item Variant Settings omits taxes."""
	company = get_store_company()
	if not company or get_base_tax_row(variant_doc.get("taxes") or [], company):
		return
	rows = frappe.get_all("Item Tax", filters={"parenttype": "Item", "parent": template_name}, fields=["*"])
	if base := get_base_tax_row(rows, company):
		variant_doc.append("taxes", {"item_tax_template": base.item_tax_template})


def set_new_product_hsn(item_doc):
	"""A new product takes its category's HSN code, else the one its title suggests, only where GST applies
	or India Compliance requires a code. Product → Tax changes it later."""
	if not item_doc.meta.has_field("gst_hsn_code") or item_doc.get("gst_hsn_code"):
		return
	if not is_hsn_shown():
		return
	group = item_doc.item_group
	item_doc.gst_hsn_code = india.get_category_hsn(group) or india.get_title_hsn(item_doc.item_name, group)


def apply_product_tax(item_doc, *, tax_template: str | None = None, hsn_code: str | None = None) -> dict:
	"""Set the product's base rate ("" resets it to the category's) and HSN code. Returns the previous
	values, so `sync_variants` updates only the variants that inherited them."""
	company = get_store_company()
	previous = {"tax_template": None, "hsn_code": item_doc.get("gst_hsn_code")}
	base = get_base_tax_row(item_doc.get("taxes") or [], company)
	previous["tax_template"] = base.item_tax_template if base else None
	if tax_template is not None:
		template = cstr(tax_template).strip() or None
		if template and not frappe.db.exists(
			ITEM_TEMPLATE, {"name": template, "company": company, "disabled": 0}
		):
			frappe.throw(_("Choose an active tax rate of your store."))
		set_base_row(item_doc, base, template)
	if hsn_code is not None and item_doc.meta.has_field("gst_hsn_code"):
		code = cstr(hsn_code).strip() or None
		if code and not frappe.db.exists("GST HSN Code", code):
			frappe.throw(_("Choose an HSN / SAC code from the list."))
		item_doc.gst_hsn_code = code
	return previous


def set_base_row(doc, base, template: str | None):
	if base and template:
		base.item_tax_template = template
	elif base:
		doc.remove(base)
	elif template:
		doc.append("taxes", {"item_tax_template": template})


def sync_variants(item_doc, previous: dict, *, tax_template: str | None, hsn_code: str | None):
	"""ERPNext copies template fields to variants as Item Variant Settings say. Where it does not, a variant
	that still had the template's old value follows the change; one with its own value keeps it."""
	company = get_store_company()
	new_template = (cstr(tax_template).strip() or None) if tax_template is not None else None
	new_code = (cstr(hsn_code).strip() or None) if hsn_code is not None else None
	has_hsn = item_doc.meta.has_field("gst_hsn_code")
	variants = frappe.get_all(
		"Item", filters={"variant_of": item_doc.name}, fields=["name", *(["gst_hsn_code"] if has_hsn else [])]
	)
	rows_by_variant: dict[str, list] = {}
	for row in frappe.get_all(
		"Item Tax",
		filters={"parenttype": "Item", "parent": ["in", [variant.name for variant in variants] or [""]]},
		fields=["*"],
	):
		rows_by_variant.setdefault(row.parent, []).append(row)
	for variant in variants:
		base = get_base_tax_row(rows_by_variant.get(variant.name, []), company)
		current = base.item_tax_template if base else None
		follow_rate = (
			tax_template is not None and current == previous["tax_template"] and current != new_template
		)
		current_code = variant.get("gst_hsn_code") or None
		follow_code = (
			hsn_code is not None
			and has_hsn
			and current_code == (previous["hsn_code"] or None)
			and current_code != new_code
		)
		if follow_rate or follow_code:
			update_variant_tax(
				variant.name, company, new_template if follow_rate else ..., new_code if follow_code else ...
			)


def update_variant_tax(name: str, company: str | None, template, code):
	"""`...` leaves that value as it is."""
	variant = frappe.get_doc("Item", name)
	if template is not ...:
		set_base_row(variant, get_base_tax_row(variant.get("taxes") or [], company), template)
	if code is not ...:
		variant.gst_hsn_code = code
	variant.save()
