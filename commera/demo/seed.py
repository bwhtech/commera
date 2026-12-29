"""Idempotent seeder for demo.commera.app (Kora & Loom — India GST + Wholesale + Multi-variant)."""

from __future__ import annotations

import frappe
from frappe.permissions import add_permission, update_permission_property
from frappe.utils import add_days, flt, nowdate

from commera.catalog.attributes import save_swatch
from commera.catalog.collections import save_category
from commera.catalog.products import save_product, save_product_published
from commera.commera_ecommerce.doctype.commera_menu.commera_menu import (
	FOOTER,
	HEADER,
	create_entry,
)
from commera.commera_ecommerce.doctype.commera_menu.legacy_menus import (
	get_or_create_menu,
	remove_entries,
)
from commera.demo import (
	DEMO_COMPANY_GSTIN,
	DEMO_COMPANY_NAME,
	DEMO_MERCHANT_USER,
	DEMO_SHOPPER_USER,
	DEMO_WHOLESALE_PRICE_LIST,
	DEMO_WHOLESALE_USER,
)
from commera.demo.catalog_data import (
	ALL_SIZES,
	COLLECTIONS,
	COLOR_SWATCHES,
	IMG_ROOT,
	INFO_PAGES,
	PRODUCTS,
)
from commera.install_demo_data import save_standard_delivery_option
from commera.install_store_demo import (
	SALE_PRICE_LIST,
	ensure_cod_charge_account,
	get_freight_account,
	save_mode_of_payment_accounts,
)
from commera.migrate import set_live_theme
from commera.onboarding import build_setup_args, run_frappe_setup, seed_commera_settings
from commera.product_collections import add_category_collection
from commera.product_options import SIZE_ATTRIBUTE, ensure_attribute_exists
from commera.swatches import COLOUR_ATTRIBUTE
from commera.taxes.regional import india
from commera.taxes.service import apply_product_tax, bump_tax_caches, sync_variants

MERCHANT_ROLES = (
	"Commera Admin",
	"Website Manager",
	"Sales Manager",
	"Item Manager",
	"Stock Manager",
	"Accounts Manager",
)


def seed_demo_store():
	"""Provision Kora & Loom end to end: company, India GST, catalog, themes, orders, quotes, analytics."""
	frappe.flags.demo_seed_bypass = True
	try:
		company = ensure_indian_company()
		configure_site_and_gst(company)
		warehouse = ensure_demo_warehouse(company)
		ensure_price_lists()
		ensure_demo_users()
		ensure_attributes_and_swatches()
		configure_store_settings(company, warehouse)
		ensure_collections()
		seed_all_products(company, warehouse)
		configure_shipping_and_pickup(company, warehouse)
		save_mode_of_payment_accounts()
		allow_shopper_account_select()
		seed_discounts(company)
		seed_info_pages()
		seed_menus()
		configure_standard_theme()

		from commera.demo.seed_activity import seed_demo_activity

		seed_demo_activity(company, warehouse)

		from commera.demo.builder_themes import seed_demo_builder_themes

		seed_demo_builder_themes()

		set_live_theme("Commera Standard")
		bump_tax_caches()
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		frappe.clear_cache()
		print("✅ Kora & Loom demo.commera.app seeded cleanly.")
	finally:
		frappe.flags.demo_seed_bypass = False


def ensure_indian_company() -> str:
	if frappe.db.exists("Company", DEMO_COMPANY_NAME):
		return DEMO_COMPANY_NAME
	args = build_setup_args(
		store_name=DEMO_COMPANY_NAME,
		country="India",
		currency="INR",
		time_zone="Asia/Kolkata",
		chart_of_accounts="India - Chart of Accounts",
		company_abbr="KL",
		enable_telemetry=0,
	)
	run_frappe_setup(args)
	return DEMO_COMPANY_NAME


def configure_site_and_gst(company: str):
	frappe.db.set_single_value("System Settings", "language", "en")
	frappe.db.set_single_value("System Settings", "country", "India")
	frappe.db.set_single_value("System Settings", "time_zone", "Asia/Kolkata")
	frappe.db.set_single_value("Global Defaults", "default_currency", "INR")
	frappe.db.set_single_value("Global Defaults", "country", "India")
	frappe.db.set_single_value("Global Defaults", "default_company", company)
	frappe.db.set_default("currency", "INR")
	frappe.db.set_default("company", company)
	frappe.db.set_value("Currency", "INR", "enabled", 1)

	# Disable external GST API lookups in public sandbox so valid test GSTINs never fail on sandbox keys.
	if frappe.db.exists("DocType", "GST Settings"):
		frappe.db.set_single_value("GST Settings", "enable_api", 0)
		frappe.db.set_single_value("GST Settings", "validate_gstin_status", 0)
		frappe.db.set_single_value("GST Settings", "validate_hsn_code", 1)
		frappe.db.set_single_value("GST Settings", "min_hsn_digits", 6)

	ensure_company_gst_address(company)
	company_doc = frappe.get_doc("Company", company)
	company_doc.gst_category = "Registered Regular"
	company_doc.gstin = DEMO_COMPANY_GSTIN
	company_doc.save(ignore_permissions=True)

	if "india_compliance" in frappe.get_installed_apps():
		from india_compliance.gst_india.overrides.company import make_default_tax_templates

		has_templates = frappe.db.exists("Sales Taxes and Charges Template", {"company": company})
		has_item_templates = frappe.db.exists("Item Tax Template", {"company": company})
		if not has_templates or not has_item_templates:
			make_default_tax_templates(company)


def ensure_company_gst_address(company: str) -> str:
	title = "Kora & Loom Flagship Studio"
	existing = frappe.db.get_value("Address", {"address_title": title}, "name")
	addr = frappe.get_doc("Address", existing) if existing else frappe.new_doc("Address")
	addr.update(
		{
			"address_title": title,
			"address_type": "Billing",
			"address_line1": "742, 100 Feet Road, HAL 2nd Stage, Indiranagar",
			"city": "Bengaluru",
			"state": "Karnataka",
			"country": "India",
			"pincode": "560038",
			"phone": "+91 80 4123 7890",
			"email_id": "studio@demo.commera.app",
			"gstin": DEMO_COMPANY_GSTIN,
			"gst_category": "Registered Regular",
			"is_your_company_address": 1,
			"is_primary_address": 1,
			"is_shipping_address": 1,
		}
	)
	if not any(row.link_doctype == "Company" and row.link_name == company for row in addr.links):
		addr.append("links", {"link_doctype": "Company", "link_name": company})
	addr.save(ignore_permissions=True)
	return addr.name


def ensure_demo_warehouse(company: str) -> str:
	abbr = frappe.db.get_value("Company", company, "abbr") or "KL"
	wh_name = f"Indiranagar Studio - {abbr}"
	if frappe.db.exists("Warehouse", wh_name):
		return wh_name
	parent = frappe.db.get_value("Warehouse", {"company": company, "is_group": 1}, "name")
	wh = frappe.get_doc(
		{
			"doctype": "Warehouse",
			"warehouse_name": "Indiranagar Studio",
			"company": company,
			"parent_warehouse": parent,
			"is_group": 0,
		}
	)
	wh.insert(ignore_permissions=True)
	return wh.name


def ensure_price_lists():
	for name in ("Standard Selling", SALE_PRICE_LIST, DEMO_WHOLESALE_PRICE_LIST):
		if frappe.db.exists("Price List", name):
			frappe.db.set_value("Price List", name, {"currency": "INR", "selling": 1, "enabled": 1})
		else:
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": name,
					"currency": "INR",
					"selling": 1,
					"buying": 0,
					"enabled": 1,
				}
			).insert(ignore_permissions=True)


def _upsert_user(email: str, first_name: str, last_name: str, user_type: str, roles: tuple[str, ...]):
	user = frappe.get_doc("User", email) if frappe.db.exists("User", email) else frappe.new_doc("User")
	user.update(
		{
			"email": email,
			"first_name": first_name,
			"last_name": last_name,
			"enabled": 1,
			"user_type": user_type,
			"send_welcome_email": 0,
			"default_app": "commera" if user_type == "System User" else "",
		}
	)
	existing_roles = {row.role for row in user.roles}
	for role in roles:
		if role not in existing_roles and frappe.db.exists("Role", role):
			user.append("roles", {"role": role})
	user.save(ignore_permissions=True)


def ensure_demo_users():
	_upsert_user(DEMO_MERCHANT_USER, "Aarav", "Mehta", "System User", MERCHANT_ROLES)
	_upsert_user(DEMO_WHOLESALE_USER, "Siddharth", "Menon", "Website User", ("Customer",))
	_upsert_user(DEMO_SHOPPER_USER, "Ananya", "Rao", "Website User", ("Customer",))

	# Grant Commera Admin read/write on Company + Address so Merchant Admin can test Settings -> Taxes GST toggles.
	for doctype, perms in (("Company", ("read", "write")), ("Address", ("read", "write", "create"))):
		if not frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": "Commera Admin", "permlevel": 0}):
			add_permission(doctype, "Commera Admin", 0)
		for ptype in perms:
			update_permission_property(doctype, "Commera Admin", 0, ptype, 1)


def ensure_attributes_and_swatches():
	ensure_attribute_exists(COLOUR_ATTRIBUTE, "Ivory", "IVR")
	ensure_attribute_exists(SIZE_ATTRIBUTE, "One Size", "OS")
	_sync_attribute_values(COLOUR_ATTRIBUTE, [(name, meta[0]) for name, meta in COLOR_SWATCHES.items()])
	_sync_attribute_values(SIZE_ATTRIBUTE, list(ALL_SIZES))
	for color_name, (_abbr, hex_color) in COLOR_SWATCHES.items():
		save_swatch(COLOUR_ATTRIBUTE, color_name, color=hex_color)


def _sync_attribute_values(attribute: str, pairs: list[tuple[str, str]]):
	doc = frappe.get_doc("Item Attribute", attribute)
	existing = {row.attribute_value for row in doc.item_attribute_values}
	taken_abbr = {row.abbr for row in doc.item_attribute_values}
	changed = False
	for val, abbr in pairs:
		if val in existing:
			continue
		code = abbr if abbr not in taken_abbr else f"{abbr[:2]}{len(taken_abbr)}"
		doc.append("item_attribute_values", {"attribute_value": val, "abbr": code})
		taken_abbr.add(code)
		changed = True
	if changed:
		doc.save(ignore_permissions=True)


def configure_store_settings(company: str, warehouse: str):
	seed_commera_settings(company, "Standard Selling", SALE_PRICE_LIST, warehouse)
	settings = frappe.get_doc("Commera Settings")
	settings.update(
		{
			"store_name": "Kora & Loom",
			"store_category": "Fashion & Apparel",
			"contact_email": "studio@demo.commera.app",
			"contact_phone": "+91 80 4123 7890",
			"working_hours": "Mon - Sat, 10:00 - 19:30 IST",
			"onboarding_completed": 1,
			"storefront_published": 1,
			"allow_guest_checkout": 1,
			"store_pickup_enabled": 1,
			"cod_enabled": 1,
			"cod_charge": 49,
			"cod_charge_applicable_below": 1999,
			"charge_account_head": ensure_cod_charge_account(),
			"taxes_enabled": 1,
			"prices_include_tax": "No",
			"print_format": "GST Tax Invoice"
			if frappe.db.exists("Print Format", {"name": "GST Tax Invoice", "doc_type": "Sales Invoice"})
			else "Commera Invoice",
			"b2b_enabled": 1,
			"b2b_default_price_list": DEMO_WHOLESALE_PRICE_LIST,
			"b2b_allow_quotes": 1,
			"b2b_require_po_number": 0,
			"newsletter_title": "Studio Dispatches",
			"newsletter_description": "Small-batch textile drops, harvest coffee roasts, and Indiranagar studio events.",
			"copyright_text": "Kora & Loom Retail Pvt. Ltd. Built on Commera.",
			"instagram_url": "https://instagram.com/koraandloom.demo",
		}
	)
	settings.save(ignore_permissions=True)

	ws = frappe.get_doc("Website Settings")
	ws.app_name = "Kora & Loom"
	ws.title_prefix = "Kora & Loom"
	ws.banner_image = f"{IMG_ROOT}/kora-loom-mark.svg"
	ws.footer_logo = f"{IMG_ROOT}/kora-loom-mark.svg"
	ws.favicon = f"{IMG_ROOT}/kora-loom-mark.svg"
	ws.robots_txt = "User-agent: *\nDisallow: /\n"
	ws.save(ignore_permissions=True)


def ensure_collections():
	for item in COLLECTIONS:
		name = item["name"]
		if not frappe.db.exists("Item Group", name):
			save_category(name)
		if frappe.get_meta("Item Group").has_field("image"):
			frappe.db.set_value("Item Group", name, "image", item["image"])
		coll_name = add_category_collection(name)
		if coll_name:
			updates = {"meta_description": item["description"], "og_image": item["image"]}
			if frappe.get_meta("Commera Collection").has_field("image"):
				updates["image"] = item["image"]
			frappe.db.set_value("Commera Collection", coll_name, updates)


def _find_gst_item_template(company: str, rate: int) -> str | None:
	abbr = frappe.db.get_value("Company", company, "abbr") or "KL"
	candidates = (
		f"GST {rate}% - {abbr}",
		f"GST {rate}.0% - {abbr}",
	)
	for name in candidates:
		if frappe.db.exists("Item Tax Template", {"name": name, "company": company, "disabled": 0}):
			return name
	matches = frappe.get_all(
		"Item Tax Template",
		filters={"company": company, "disabled": 0, "title": ["like", f"GST {rate}%"]},
		pluck="name",
		limit=1,
	)
	return matches[0] if matches else None


def _ensure_hsn_code(code: str, description: str):
	if not frappe.db.exists("DocType", "GST HSN Code") or frappe.db.exists("GST HSN Code", code):
		return
	frappe.get_doc({"doctype": "GST HSN Code", "hsn_code": code, "description": description}).insert(
		ignore_permissions=True
	)


def _upsert_item_price(item_code: str, price_list: str, rate: float):
	existing = frappe.db.get_value(
		"Item Price", {"item_code": item_code, "price_list": price_list}, "name"
	)
	if existing:
		frappe.db.set_value("Item Price", existing, {"price_list_rate": flt(rate), "currency": "INR"})
		return
	frappe.get_doc(
		{
			"doctype": "Item Price",
			"item_code": item_code,
			"price_list": price_list,
			"currency": "INR",
			"selling": 1,
			"price_list_rate": flt(rate),
		}
	).insert(ignore_permissions=True)


def _seed_one_product(spec: dict, company: str) -> list[tuple[str, int, float]]:
	"""Create/update one Kora & Loom product with variants, HSN, GST slab, prices, and images."""
	title = spec["title"]
	_ensure_hsn_code(spec["hsn"], f"{title} ({spec['category']})")

	if not frappe.db.exists("Item", title):
		save_product(
			title=title,
			category=spec["category"],
			options=spec["options"],
			price=spec["price"],
			sale_price=spec.get("sale_price"),
		)

	template = frappe.get_doc("Item", title)
	template.description = spec["description"]
	template.brand = "Kora & Loom"
	gst_template = _find_gst_item_template(company, spec["gst_rate"])
	previous = apply_product_tax(template, tax_template=gst_template, hsn_code=spec["hsn"])
	template.save(ignore_permissions=True)
	sync_variants(template, previous, tax_template=gst_template, hsn_code=spec["hsn"])

	configurator = frappe.db.get_value("Style Attribute Configurator", {"item_template": title}, "name")
	variants = frappe.get_all(
		"Style Attribute Variant",
		filters={"configurator": configurator},
		fields=["name", "attribute_value"],
	)
	sold_out = set(spec.get("sold_out_skus") or ())
	size_prices = spec.get("size_prices") or {}
	stock_rows: list[tuple[str, int, float]] = []

	for row in variants:
		stock_rows.extend(_configure_variant(row.name, row.attribute_value, spec, sold_out, size_prices))

	save_product_published(title, 1)
	return stock_rows


def _configure_variant(
	variant_name: str,
	attr_value: str,
	spec: dict,
	sold_out: set,
	size_prices: dict,
) -> list[tuple[str, int, float]]:
	variant = frappe.get_doc("Style Attribute Variant", variant_name)
	images = spec["images"].get(attr_value) or next(iter(spec["images"].values()))
	variant.images = []
	for img in images:
		variant.append("images", {"image": img})
	variant.save(ignore_permissions=True)

	stock_rows: list[tuple[str, int, float]] = []
	for size_row in variant.sizes:
		retail, sale, wholesale = size_prices.get(
			size_row.size,
			(spec["price"], spec.get("sale_price"), spec["wholesale_price"]),
		)
		_upsert_item_price(size_row.item_code, "Standard Selling", retail)
		if sale:
			_upsert_item_price(size_row.item_code, SALE_PRICE_LIST, sale)
		_upsert_item_price(size_row.item_code, DEMO_WHOLESALE_PRICE_LIST, wholesale)
		qty = 0 if (attr_value, size_row.size) in sold_out else spec["stock"]
		stock_rows.append((size_row.item_code, qty, round(wholesale * 0.65, 2)))
	return stock_rows


def seed_all_products(company: str, warehouse: str):
	if not frappe.db.exists("Brand", "Kora & Loom"):
		frappe.get_doc({"doctype": "Brand", "brand": "Kora & Loom"}).insert(ignore_permissions=True)

	stock_rows: list[tuple[str, int, float]] = []
	for spec in PRODUCTS:
		stock_rows.extend(_seed_one_product(spec, company))

	_receive_initial_stock(company, warehouse, stock_rows)


def _receive_initial_stock(company: str, warehouse: str, rows: list[tuple[str, int, float]]):
	if frappe.db.exists("Stock Entry", {"company": company, "docstatus": 1, "remarks": "Kora & Loom demo stock"}):
		return
	to_receive = [(code, qty, rate) for code, qty, rate in rows if qty > 0]
	if not to_receive:
		return
	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = "Material Receipt"
	se.company = company
	se.set_posting_time = 1
	se.posting_date = add_days(nowdate(), -30)
	se.remarks = "Kora & Loom demo stock"
	for code, qty, rate in to_receive:
		se.append(
			"items",
			{
				"item_code": code,
				"qty": qty,
				"t_warehouse": warehouse,
				"basic_rate": rate,
			},
		)
	se.insert(ignore_permissions=True)
	se.submit()


def configure_shipping_and_pickup(company: str, warehouse: str):
	freight = get_freight_account()
	cost_center = frappe.db.get_value("Cost Center", {"company": company, "is_group": 0}, "name")
	std_service = save_standard_delivery_option(99, 1999, "INR")

	express_name = "Express Air"
	if not frappe.db.exists("Shipping Service", express_name):
		frappe.get_doc(
			{
				"doctype": "Shipping Service",
				"title": express_name,
				"description": "Priority air dispatch across metro India in 1-2 business days.",
				"delivery_time": "1-2 business days",
				"enabled": 1,
				"backup_charge": 249,
			}
		).insert(ignore_permissions=True)

	rule_name = "Standard Shipping"
	rule = frappe.get_doc("Shipping Rule", rule_name) if frappe.db.exists("Shipping Rule", rule_name) else frappe.new_doc("Shipping Rule")
	rule.update(
		{
			"label": rule_name,
			"shipping_rule_type": "Selling",
			"calculate_based_on": "Net Total",
			"company": company,
			"account": freight,
			"cost_center": cost_center,
		}
	)
	rule.conditions = []
	rule.append("conditions", {"from_value": 0, "to_value": 1999, "shipping_amount": 99, "shipping_service": std_service})
	rule.append("conditions", {"from_value": 1999, "to_value": 0, "shipping_amount": 0, "free_shipping": 1, "shipping_service": std_service})
	rule.save(ignore_permissions=True)
	frappe.db.set_single_value("Commera Settings", "shipping_rule", rule.name)

	# Wire Indiranagar Studio address as the Store Pickup location for the warehouse.
	pickup_title = "Kora & Loom Indiranagar Pickup"
	existing_pickup = frappe.db.get_value("Address", {"address_title": pickup_title}, "name")
	pickup = frappe.get_doc("Address", existing_pickup) if existing_pickup else frappe.new_doc("Address")
	pickup.update(
		{
			"address_title": pickup_title,
			"address_type": "Warehouse",
			"address_line1": "742, 100 Feet Road, Indiranagar",
			"city": "Bengaluru",
			"state": "Karnataka",
			"country": "India",
			"pincode": "560038",
			"phone": "+91 80 4123 7890",
			"custom_store_location": 1,
		}
	)
	if not any(row.link_doctype == "Warehouse" and row.link_name == warehouse for row in pickup.links):
		pickup.append("links", {"link_doctype": "Warehouse", "link_name": warehouse})
	pickup.save(ignore_permissions=True)


def allow_shopper_account_select():
	if frappe.db.exists("Custom DocPerm", {"parent": "Account", "role": "Customer", "permlevel": 0}):
		return
	add_permission("Account", "Customer", 0)
	update_permission_property("Account", "Customer", 0, "read", 0)
	update_permission_property("Account", "Customer", 0, "select", 1)


def _ensure_discount(title: str, code: str, fields: dict):
	if frappe.db.exists("Commera Discount Code", {"code": code}):
		return
	doc = frappe.new_doc("Commera Discount")
	doc.update({"title": title, "method": "Code", "enabled": 1, "currency": "INR", **fields})
	doc.insert(ignore_permissions=True)
	frappe.get_doc({"doctype": "Commera Discount Code", "code": code, "discount": doc.name}).insert(
		ignore_permissions=True
	)


def seed_discounts(company: str):
	_ensure_discount(
		"Welcome 10% Off",
		"WELCOME10",
		{
			"discount_type": "Amount Off Order",
			"value_type": "Percentage",
			"value": 10,
			"applies_to": "All Products",
			"minimum_requirement": "None",
		},
	)
	_ensure_discount(
		"Flat ₹500 Off Orders Above ₹2,500",
		"FLAT500",
		{
			"discount_type": "Amount Off Order",
			"value_type": "Fixed Amount",
			"value": 500,
			"fixed_applies_to": "Once Per Order",
			"applies_to": "All Products",
			"minimum_requirement": "Subtotal",
			"minimum_subtotal": 2500,
		},
	)
	_ensure_discount(
		"Complimentary Shipping",
		"FREESHIP",
		{
			"discount_type": "Free Shipping",
			"minimum_requirement": "None",
		},
	)


def _upsert_info_page(spec: dict):
	existing = frappe.db.get_value("Shop Web Page", {"route": spec["route"]}, "name") or (
		spec["title"] if frappe.db.exists("Shop Web Page", spec["title"]) else None
	)
	doc = frappe.get_doc("Shop Web Page", existing) if existing else frappe.new_doc("Shop Web Page")
	if doc.is_new():
		doc.name = spec["title"]
	doc.update(
		{
			"route": spec["route"],
			"content": spec["content"],
			"published": 1,
		}
	)
	doc.save(ignore_permissions=True)


def seed_info_pages():
	for spec in INFO_PAGES:
		_upsert_info_page(spec)


def seed_menus():
	header_menu = get_or_create_menu("Main Navigation", HEADER)
	remove_entries(header_menu)
	header_items = (
		("Shop All", "URL", "/products"),
		("Apparel", "Item Group", ["Apparel"]),
		("Bags & Leather", "Item Group", ["Bags & Leather"]),
		("Home & Tableware", "Item Group", ["Home & Tableware"]),
		("Pantry & Brew", "Item Group", ["Pantry & Brew"]),
		("Bath & Botanicals", "Item Group", ["Bath & Botanicals"]),
	)
	for order, (label, link_type, target) in enumerate(header_items, start=1):
		create_entry(header_menu, label, link_type=link_type, link_target=target, display_order=order)

	footer_menu = get_or_create_menu("Footer Navigation", FOOTER)
	remove_entries(footer_menu)
	columns = (
		(
			"Shop",
			(
				("All Products", "URL", "/products"),
				("Apparel", "Item Group", ["Apparel"]),
				("Bags & Leather", "Item Group", ["Bags & Leather"]),
				("Home & Tableware", "Item Group", ["Home & Tableware"]),
				("Pantry & Brew", "Item Group", ["Pantry & Brew"]),
			),
		),
		(
			"Studio & Trade",
			(
				("About Kora & Loom", "Page", "About Kora & Loom"),
				("Wholesale Program", "Page", "Wholesale & Hospitality"),
				("Apply for Wholesale", "URL", "/b2b/apply"),
				("Shipping & Returns", "Page", "Shipping & Returns"),
			),
		),
		(
			"Demo Sandbox",
			(
				("Demo Launchpad & Guide", "URL", "/demo"),
				("My Account & Orders", "URL", "/account/dashboard"),
				("Wholesale Quotes", "URL", "/account/quotes"),
				("Track an Order", "URL", "/track-order"),
			),
		),
	)
	for col_order, (col_title, links) in enumerate(columns, start=1):
		parent = create_entry(footer_menu, col_title, display_order=col_order)
		for link_order, (label, link_type, target) in enumerate(links, start=1):
			create_entry(parent.name, label, link_type=link_type, link_target=target, display_order=link_order)

	frappe.db.set_single_value("Shop Theme Settings", "header_menu", header_menu)
	frappe.db.set_single_value("Shop Theme Settings", "footer_menu", footer_menu)


def configure_standard_theme():
	settings = frappe.get_doc("Commera Standard Settings")
	settings.update(
		{
			"color_scheme": "Light",
			"corners": "Subtle",
			"card_image_ratio": "Portrait",
			"card_image_fit": "Crop",
			"show_vendor": 1,
			"brand_color": "#A84A2F",
			"brand_text_color": "#FFFFFF",
			"font": "Inter",
			"heading_font": "Cormorant Garamond",
		}
	)
	settings.save(ignore_permissions=True)

	collection_blocks = []
	for idx, item in enumerate(COLLECTIONS, start=1):
		coll_id = frappe.db.get_value("Commera Collection", {"title": item["name"]}, "name")
		if coll_id:
			collection_blocks.append(
				{
					"id": f"tile-{idx}",
					"type": "tile",
					"settings": {
						"collection": coll_id,
						"title": item["name"],
						"image": item["image"],
					},
				}
			)

	home_layout = {
		"sections": [
			{
				"id": "hero",
				"type": "hero",
				"hidden": False,
				"settings": {
					"badge": "Indiranagar Studio · Bengaluru",
					"heading": "Handloom linen, studio stoneware & single-estate pantry.",
					"text": "Small-batch Indian craft built for daily rituals — direct to shoppers and wholesale hospitality partners.",
					"primary_label": "Shop the Collection",
					"primary_url": "/products",
					"secondary_label": "Wholesale & Trade",
					"secondary_url": "/b2b/apply",
				},
				"blocks": [
					{
						"id": "slide-1",
						"type": "slide",
						"settings": {
							"image": f"{IMG_ROOT}/hero-main.webp",
							"alt": "Kora and Loom studio linen, stoneware, and leather goods",
						},
					}
				],
			},
			{
				"id": "collections",
				"type": "collection_tiles",
				"hidden": False,
				"settings": {},
				"blocks": collection_blocks,
			},
			{
				"id": "featured",
				"type": "featured_products",
				"hidden": False,
				"settings": {
					"title": "Studio Favourites",
					"link_label": "Shop all",
					"link_url": "/products",
					"source": "newest",
				},
				"blocks": [],
			},
			{
				"id": "story",
				"type": "image_with_text",
				"hidden": False,
				"settings": {
					"image": f"{IMG_ROOT}/story-atelier.webp",
					"badge": "Direct from Artisans",
					"heading": "Woven in Bengal, thrown in Pondicherry, roasted in Bengaluru.",
					"text": "Every product carries its authentic HSN classification and Indian GST compliance — toggle tax-inclusive pricing or wholesale trade rates right from the live demo bar below.",
					"button_label": "Read Our Story",
					"button_url": "/page/about",
				},
				"blocks": [],
			},
			{
				"id": "on-sale",
				"type": "featured_products",
				"hidden": False,
				"settings": {
					"title": "On Sale",
					"link_label": "Shop sale",
					"link_url": "/products?has_discount=1",
					"source": "on_sale",
				},
				"blocks": [],
			},
			{
				"id": "wholesale-story",
				"type": "image_with_text",
				"hidden": False,
				"settings": {
					"image": f"{IMG_ROOT}/wholesale-showroom.webp",
					"badge": "Hospitality & Retail Trade",
					"heading": "Built for boutiques, cafés & design hotels.",
					"text": "Switch into Wholesale Buyer mode in one click to preview Malabar House Hospitality trade pricing, Purchase Order checkout, and live quote negotiations.",
					"button_label": "Explore Wholesale",
					"button_url": "/page/wholesale-program",
				},
				"blocks": [],
			},
		]
	}

	filters = {"theme": "Commera Standard", "page": "index"}
	existing = frappe.db.exists("Theme Layout", filters)
	tl = frappe.get_doc("Theme Layout", existing) if existing else frappe.new_doc("Theme Layout").update(filters)
	payload = frappe.as_json(home_layout)
	tl.draft_layout = payload
	tl.published_layout = payload
	tl.save(ignore_permissions=True)

	header_filters = {"theme": "Commera Standard", "page": "header_group"}
	h_existing = frappe.db.exists("Theme Layout", header_filters)
	if h_existing:
		htl = frappe.get_doc("Theme Layout", h_existing)
	else:
		htl = frappe.new_doc("Theme Layout").update(header_filters)
	header_layout = frappe.as_json(
		{
			"sections": [
				{
					"id": "announcement",
					"type": "announcement_bar",
					"hidden": False,
					"settings": {
						"text": "Free shipping over ₹1,999 · Use code WELCOME10 for 10% off · Switch themes, GST & Wholesale below",
						"url": "/demo",
					},
					"blocks": [],
				},
				{"id": "header", "type": "header", "hidden": False, "settings": {}, "blocks": []},
			]
		}
	)
	htl.draft_layout = header_layout
	htl.published_layout = header_layout
	htl.save(ignore_permissions=True)

	preview_url = f"{IMG_ROOT}/theme-preview-standard.webp"
	if frappe.db.exists("Shop Theme", "Commera Standard"):
		frappe.db.set_value(
			"Shop Theme",
			"Commera Standard",
			{"thumbnail": preview_url, "thumbnail_dark": preview_url},
			update_modified=False,
		)
