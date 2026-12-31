"""India Compliance (GST) adapter, used only when `india_compliance` is installed. A buyer's GSTIN stays
off every record it reads until the order is confirmed, so no portal call happens before that."""

from contextlib import contextmanager

import frappe
from frappe import _
from frappe.query_builder.functions import Length
from frappe.utils import cint, cstr, flt

APP = "india_compliance"
GST_STATUS_TO_CATEGORY = {
	"registered": "Registered Regular",
	"composition": "Registered Composition",
	"unregistered": "Unregistered",
}
CATEGORY_TO_GST_STATUS = {value: key for key, value in GST_STATUS_TO_CATEGORY.items()}
GST_SETTINGS_URL = "/app/gst-settings"
GST_ADDRESS_FIELDS = ("address_line1", "city", "state", "pincode")

# Curated 8-digit HSN codes for category defaults and search. Each is used only if the site has it.
HSN_CATALOG = (
	("61091000", "T-shirts & tops (cotton)", "Fashion", ("t-shirt", "tshirt", "tee", "top", "kurta", "vest")),
	("62052000", "Shirts (cotton)", "Fashion", ("shirt", "polo", "button")),
	("62044290", "Dresses & apparel (cotton)", "Fashion", ("dress", "skirt", "gown", "ethnic", "apparel")),
	("64039990", "Footwear (leather)", "Fashion", ("boot", "loafer", "leather shoe", "sandal")),
	(
		"64041990",
		"Sneakers & fabric footwear",
		"Fashion",
		("sneaker", "shoe", "footwear", "trainer", "slipper"),
	),
	(
		"42022110",
		"Handbags, bags & wallets",
		"Fashion",
		("bag", "handbag", "wallet", "purse", "backpack", "tote"),
	),
	("61102000", "Sweaters & cardigans (cotton)", "Fashion", ("cardigan", "sweater", "pullover", "hoodie")),
	("62046200", "Jeans, trousers & shorts (cotton)", "Fashion", ("jeans", "trouser", "shorts", "overalls")),
	("61046300", "Leggings & joggers (synthetic)", "Fashion", ("legging", "jogger")),
	(
		"33049990",
		"Skincare & makeup",
		"Beauty",
		("skin", "cream", "serum", "makeup", "lip", "beauty", "cosmetic"),
	),
	("33030010", "Perfumes & fragrances", "Beauty", ("perfume", "fragrance", "cologne", "scent", "mist")),
	("33051090", "Shampoo & haircare", "Beauty", ("shampoo", "hair", "conditioner")),
	("94036000", "Wooden furniture", "Home", ("furniture", "table", "chair", "desk", "shelf", "bed", "sofa")),
	(
		"69120010",
		"Ceramic tableware & kitchenware",
		"Home",
		("ceramic", "mug", "plate", "bowl", "cup", "kitchen"),
	),
	("21069099", "Packaged food & pantry", "Food", ("food", "snack", "spice", "sauce", "honey", "pantry")),
	("09024020", "Tea & beverages", "Food", ("tea", "chai", "coffee", "drink")),
	("19053100", "Biscuits, cookies & bakery", "Food", ("biscuit", "cookie", "cake", "bakery", "pastry")),
	("85171300", "Smartphones & mobile devices", "Electronics", ("phone", "smartphone", "mobile")),
	("84713010", "Laptops & computers", "Electronics", ("laptop", "computer", "notebook", "pc")),
	(
		"85183000",
		"Headphones, earbuds & speakers",
		"Electronics",
		("headphone", "earbud", "audio", "speaker"),
	),
	("85044090", "Chargers & power adapters", "Electronics", ("charger", "adapter", "cable", "power")),
	("49011010", "Printed books", "Other", ("book", "magazine", "stationery")),
)


def is_installed() -> bool:
	return APP in frappe.get_installed_apps()


def is_indian_company(company: str | None) -> bool:
	return bool(company and frappe.get_cached_value("Company", company, "country") == "India")


def is_gst_registered(company: str | None) -> bool:
	"""India Compliance charges GST only for a registered seller."""
	if not is_installed() or not is_indian_company(company):
		return False
	return (frappe.get_cached_value("Company", company, "gst_category") or "Unregistered") != "Unregistered"


def get_state_code(state: str | None) -> str | None:
	if not state or not is_installed():
		return None
	from india_compliance.gst_india.constants import STATE_NUMBERS

	return STATE_NUMBERS.get(state)


def get_state_numbers() -> dict[str, str]:
	if not is_installed():
		return {}
	from india_compliance.gst_india.constants import STATE_NUMBERS

	return dict(STATE_NUMBERS)


def is_hsn_required(company: str | None = None) -> bool:
	if not is_installed() or (company and not is_indian_company(company)):
		return False
	return bool(cint(frappe.db.get_single_value("GST Settings", "validate_hsn_code")))


def guess_gst_category(gstin: str | None, country: str | None = "India") -> str:
	from india_compliance.gst_india.utils import guess_gst_category as guess

	return guess(gstin, country) or "Unregistered"


def validate_cached_gstin(gstin: str, transaction_date):
	"""Use the same local check as India Compliance at submission. Never request a status refresh here."""
	if not is_installed() or not frappe.db.get_single_value("GST Settings", "validate_gstin_status"):
		return
	from india_compliance.gst_india.doctype.gstin.gstin import (
		is_status_refresh_required,
		validate_gstin_status,
	)

	if frappe.db.exists("GSTIN", gstin) and not is_status_refresh_required(gstin, transaction_date):
		validate_gstin_status(frappe.get_doc("GSTIN", gstin), transaction_date=transaction_date, throw=True)


def is_oidar_gstin(gstin: str | None) -> bool:
	if not gstin or not is_installed():
		return False
	from india_compliance.gst_india.utils import is_oidar_gstin as check_oidar

	return bool(check_oidar(gstin))


def get_company_gstin(company: str | None) -> str | None:
	if not company or not is_installed():
		return None
	address = get_company_gst_address(company)
	return (address and address["gstin"]) or frappe.get_cached_value("Company", company, "gstin") or None


# Cart taxes


PICKUP_LOCKED_FIELDS = (
	"customer_address",
	"address_display",
	"shipping_address_name",
	"shipping_address",
	"billing_address_gstin",
	"gst_category",
)


@contextmanager
def gst_template_access():
	"""ERPNext develop checks the session user in get_taxes_and_charges, which India Compliance calls for the
	template it picked. A shopper has no access, so this call alone runs elevated."""
	if frappe.session.user == "Administrator" or not is_installed():
		yield
		return
	from commera.platform.session import system_user_session

	with system_user_session():
		yield


def keep_pickup_address_clear(doc):
	"""Prevent ERPNext's set_missing_values from pulling a saved personal or GSTIN address onto a pickup."""
	for field in PICKUP_LOCKED_FIELDS:
		if field not in doc.dont_update_if_missing:
			doc.dont_update_if_missing.append(field)


def clear_pickup_addresses(doc):
	doc.update(
		{
			"customer_address": None,
			"address_display": None,
			"shipping_address_name": None,
			"shipping_address": None,
			"billing_address_gstin": None,
			"gst_category": "Unregistered",
		}
	)
	if accepted := doc.flags.get("accepted_addresses"):
		accepted.update(
			customer_address=None, address_display=None, shipping_address_name=None, shipping_address=None
		)
	keep_pickup_address_clear(doc)


def apply_gst_details(quotation, pickup_warehouse: str | None = None):
	"""Let India Compliance set place of supply and the GST template for the cart's addresses. Pickup is
	supplied at the store, so its address stands in for the buyer's."""
	from india_compliance.gst_india.overrides.transaction import get_gst_details

	if pickup_warehouse:
		clear_pickup_addresses(quotation)
	party_details = quotation.as_dict()
	billing_category = (
		None
		if pickup_warehouse
		else frappe.db.get_value("Address", quotation.customer_address, "gst_category")
	)
	party_details.gst_category = billing_category
	if pickup_warehouse and (pickup_address := get_pickup_address(pickup_warehouse)):
		party_details.update(
			customer_address=pickup_address,
			shipping_address_name=pickup_address,
			billing_address_gstin=None,
			gst_category="Unregistered",
		)
	if not party_details.get("company_gstin"):
		set_company_gstin(quotation, party_details)
	with gst_template_access():
		details = get_gst_details(
			party_details, quotation.doctype, quotation.company, update_place_of_supply=True
		)
	quotation.update(details)
	if pickup_warehouse:
		quotation.billing_address_gstin = None
		quotation.gst_category = "Unregistered"
	else:
		quotation.gst_category = billing_category or "Unregistered"


def set_company_gstin(quotation, party_details):
	address = get_company_gst_address(quotation.company)
	if address and address["gstin"]:
		quotation.company_address = party_details.company_address = address["name"]
		quotation.company_gstin = party_details.company_gstin = address["gstin"]


def get_pickup_address(warehouse: str) -> str | None:
	from commera.shipping.pickup import get_pickup_addresses

	pickup = get_pickup_addresses([warehouse]).get(warehouse)
	return pickup.name if pickup else None


# Billing addresses


def use_address_without_gstin(quotation):
	"""A cart never bills an address with a GSTIN: India Compliance may check a billed GSTIN on the portal
	when the cart saves. A saved one is billed through the buyer's copy without it until confirmation."""
	address = quotation.customer_address
	if not address or not frappe.get_meta("Address").has_field("gstin"):
		return
	if not frappe.db.get_value("Address", address, "gstin"):
		return
	copy = get_address_copy(address, get_party(quotation), gstin=None, title=None)
	set_billing_address(quotation, address, copy)
	quotation.billing_address_gstin = None
	quotation.gst_category = frappe.db.get_value("Address", copy, "gst_category") or "Unregistered"


def attach_business_address(doc) -> str | None:
	"""At confirmation, bill the GSTIN through a copy of the address that carries it. Written directly, so it
	is neither looked up nor copied to the Customer. Returns a staff note on failure."""
	from commera.taxes.tax_ids import is_gstin

	gstin = doc.get("commera_billing_tax_id")
	if not gstin or not is_gstin(gstin):
		return None
	company_gstin = doc.get("company_gstin") or get_company_gstin(doc.company)
	if company_gstin and gstin == company_gstin:
		return _("GSTIN {0} matches the seller's GSTIN, so it was not attached to the order.").format(gstin)
	if is_oidar_gstin(gstin):
		return _("OIDAR GSTIN {0} cannot be billed on a store order, so it was not attached.").format(gstin)
	if doc.get("custom_is_store_pickup"):
		return attach_pickup_gstin(doc, gstin)
	address = doc.customer_address
	if not address:
		return None
	country, current = frappe.db.get_value("Address", address, ["country", "gstin"]) or (None, None)
	if country != "India" or current == gstin:
		return None
	frappe.db.savepoint("commera_business_address")
	try:
		copy = get_address_copy(address, get_party(doc), gstin=gstin, title=doc.get("commera_billing_name"))
	except Exception:
		frappe.db.rollback(save_point="commera_business_address")
		frappe.log_error(
			"Business billing address failed", reference_doctype=doc.doctype, reference_name=doc.name
		)
		return _("GSTIN {0} is printed on the order, but no billing address could carry it.").format(gstin)
	set_billing_address(doc, address, copy)
	doc.billing_address_gstin = gstin
	doc.gst_category = frappe.db.get_value("Address", copy, "gst_category")
	return None


def attach_pickup_gstin(doc, gstin: str) -> str | None:
	"""Store pickup collects no buyer address; record the GSTIN on the order without cloning an unchosen one."""
	clear_pickup_addresses(doc)
	doc.billing_address_gstin = gstin
	doc.gst_category = guess_gst_category(gstin, "India")
	if cint(frappe.db.get_single_value("GST Settings", "enable_e_invoice")):
		return _(
			"GSTIN {0} is on this pickup order without a buyer billing address. Add a billing address before generating an e-Invoice."
		).format(gstin)
	return None


def preserve_pickup_gst_identity(doc):
	"""Keep pickup address and GSTIN fields clear of auto-fetched personal addresses on orders and invoices."""
	if not is_installed() or doc.get("customer_address"):
		return
	if doc.get("custom_is_store_pickup") and is_gst_registered(doc.company):
		keep_pickup_address_clear(doc)
	elif doc.get("commera_billing_tax_id") and doc.get("billing_address_gstin"):
		keep_pickup_address_clear(doc)


def copy_pickup_gst_to_invoice(target_doc, source_doc):
	"""Restore pickup GSTIN after get_mapped_doc's set_missing_values auto-fills the customer's personal address."""
	from commera.sdk import STORE_ORDER_TYPE

	if (
		not source_doc
		or source_doc.doctype != "Sales Order"
		or source_doc.order_type != STORE_ORDER_TYPE
		or not source_doc.get("custom_is_store_pickup")
		or not is_installed()
		or source_doc.get("customer_address")
		or not source_doc.get("billing_address_gstin")
	):
		return
	clear_pickup_addresses(target_doc)
	target_doc.billing_address_gstin = source_doc.billing_address_gstin
	target_doc.gst_category = source_doc.gst_category


def get_party(doc) -> str:
	return doc.get("party_name") if doc.doctype == "Quotation" else doc.get("customer")


def set_billing_address(quotation, old: str, new: str):
	from erpnext.accounts.party import render_address

	if old == new:
		return
	quotation.customer_address = new
	quotation.address_display = render_address(new, check_permissions=False)
	# A paid order restores the cart's accepted addresses on validate; the billing one changes here.
	if accepted := quotation.flags.get("accepted_addresses"):
		accepted.update(customer_address=new, address_display=quotation.address_display)


def get_address_copy(source: str, party: str, *, gstin: str | None, title: str | None) -> str:
	"""The party's copy of `source` that carries `gstin` (None: no GSTIN), made if missing."""
	doc = frappe.get_doc("Address", source)
	title = cstr(title).strip()[: frappe.db.VARCHAR_LEN] or doc.address_title
	if existing := find_address_copy(doc, party, gstin, title):
		return existing
	copy = frappe.copy_doc(doc)
	copy.update(
		{
			"address_title": title,
			"address_type": "Billing",
			"gstin": None,
			"gst_category": "Unregistered",
			"is_primary_address": 0,
			"is_shipping_address": 0,
		}
	)
	copy.set("links", [{"link_doctype": "Customer", "link_name": party}])
	copy.insert(ignore_permissions=True)
	if gstin:
		category = guess_gst_category(gstin, copy.country)
		frappe.db.set_value("Address", copy.name, {"gstin": gstin, "gst_category": category})
	return copy.name


def find_address_copy(doc, party: str, gstin: str | None, title: str) -> str | None:
	fields = ("address_line1", "address_line2", "city", "state", "pincode", "country")
	filters = [
		["Address", field, "=", doc.get(field)] if doc.get(field) else ["Address", field, "is", "not set"]
		for field in fields
	]
	filters += [
		["Address", "gstin", "=", gstin] if gstin else ["Address", "gstin", "is", "not set"],
		["Address", "disabled", "=", 0],
		["Dynamic Link", "link_doctype", "=", "Customer"],
		["Dynamic Link", "link_name", "=", party],
	]
	if gstin:
		filters.append(["Address", "address_title", "=", title])
	matches = frappe.get_all("Address", filters=filters, pluck="name", order_by="creation desc", limit=1)
	return matches[0] if matches else None


# Seller registration


def get_untaxed_template(company: str, treatment: str) -> str | None:
	"""India Compliance's own 0% template for a treatment, such as Nil-Rated or Non-GST."""
	if not is_installed() or not is_indian_company(company):
		return None
	return frappe.db.get_value(
		"Item Tax Template", {"company": company, "gst_treatment": treatment, "disabled": 0}, "name"
	)


def get_company_gst_addresses(company: str) -> list[dict]:
	names = frappe.get_all(
		"Dynamic Link",
		filters={"parenttype": "Address", "link_doctype": "Company", "link_name": company},
		pluck="parent",
	)
	if not names:
		return []
	rows = frappe.get_all(
		"Address",
		filters={"name": ["in", names], "disabled": 0},
		fields=[
			"name",
			"address_title",
			"address_line1",
			"city",
			"state",
			"pincode",
			"gstin",
			"is_your_company_address",
		],
		order_by="is_your_company_address desc, is_primary_address desc, creation asc",
	)
	return [
		{
			"name": row.name,
			"title": row.address_title or row.name,
			"summary": ", ".join(
				part for part in (row.address_line1, row.city, row.state, row.pincode) if part
			),
			"state": row.state or "",
			"state_code": get_state_code(row.state) or "",
			"gstin": row.gstin or "",
			"is_company_address": bool(cint(row.is_your_company_address)),
		}
		for row in rows
	]


def get_company_gst_address(company: str) -> dict | None:
	addresses = [row for row in get_company_gst_addresses(company) if row["is_company_address"]]
	return next((row for row in addresses if row["gstin"]), None) or next(iter(addresses), None)


def is_gst_address_missing(company: str | None) -> bool:
	return is_gst_registered(company) and not any(row["gstin"] for row in get_company_gst_addresses(company))


def get_registration(company: str) -> dict | None:
	"""The seller's GST registration and what India Compliance still needs, for Settings → Taxes."""
	if not is_installed() or not is_indian_company(company):
		return None
	values = frappe.db.get_value("Company", company, ["gstin", "gst_category"], as_dict=True)
	gst_status = CATEGORY_TO_GST_STATUS.get(values.gst_category or "Unregistered", "registered")
	settings = frappe.get_cached_doc("GST Settings")
	address = get_company_gst_address(company)
	registered = gst_status != "unregistered"
	missing = []
	if registered and not cstr(values.gstin).strip():
		missing.append("gstin")
	if is_gst_address_missing(company):
		missing.append("address")
	if registered and not any(
		row.company == company and row.account_type == "Output" for row in settings.gst_accounts
	):
		missing.append("gst_accounts")
	return {
		"can_edit": can_edit_registration(company),
		"can_add_address": can_edit_registration(company)
		and bool(frappe.has_permission("Address", "create")),
		"gst_status": gst_status,
		"gstin": cstr(values.gstin).strip(),
		"company_address": address["name"] if address else "",
		"company_state": address["state"] if address else "",
		"company_state_code": cstr(get_state_code(address["state"])) if address else "",
		"addresses": get_company_gst_addresses(company),
		"states": sorted(get_state_numbers()),
		"missing": missing,
		# ERP-wide India Compliance settings, shown read-only with a link to change them in ERP.
		"erp_settings": {
			"min_hsn_digits": cstr(settings.min_hsn_digits or "6"),
			"validate_hsn_code": bool(cint(settings.validate_hsn_code)),
			"hsn_wise_tax_breakup": bool(cint(settings.hsn_wise_tax_breakup)),
			"round_off_gst_values": bool(cint(settings.round_off_gst_values)),
			"e_invoice": bool(cint(settings.enable_e_invoice)),
			"e_waybill": bool(cint(settings.enable_e_waybill)),
			"gstin_lookup": can_look_up_gstin(),
			"url": GST_SETTINGS_URL,
		},
	}


def can_edit_registration(company: str) -> bool:
	return bool(
		frappe.has_permission("Company", "write", doc=company) and frappe.has_permission("Address", "write")
	)


def check_registration_permission(company: str | None, *, create_address: bool = False):
	frappe.has_permission("Company", "write", doc=company, throw=True)
	frappe.has_permission("Address", "write", throw=True)
	if create_address:
		frappe.has_permission("Address", "create", throw=True)


def save_registration(company: str, values: dict):
	"""The store company's GST registration and business address: ERP records, so the user needs ERP write
	permission on them. Store settings alone never change them."""
	check_registration_permission(company)
	if {"gst_status", "gstin", "gst_address"} & values.keys():
		doc = frappe.get_doc("Company", company)
		doc.check_permission("write")
		previous_gstin = doc.gstin
		if "gst_status" in values:
			status = cstr(values["gst_status"]).strip()
			if status not in GST_STATUS_TO_CATEGORY:
				frappe.throw(_("Choose a GST registration status."))
			doc.gst_category = GST_STATUS_TO_CATEGORY[status]
		if "gstin" in values:
			doc.gstin = validate_company_gstin(values["gstin"]) or None
		if doc.gst_category == "Unregistered":
			doc.gstin = None
		elif not cstr(doc.gstin).strip():
			frappe.throw(_("Enter your GSTIN to register for GST."))
		new_address = doc.gstin and values.get("gst_address")
		own_address = None
		if doc.gstin and doc.gstin != previous_gstin and not new_address:
			own_address = find_address_for_gstin(company, doc.gstin)
			if not own_address:
				frappe.throw(
					_(
						"Add the business address for GSTIN {0}. Without it, shoppers cannot check out."
					).format(doc.gstin)
				)
		doc.save()
		if new_address:
			save_company_address(company, new_address)
		else:
			sync_company_address(company, doc.gstin, doc.gst_category, own_address)
	if address := cstr(values.get("company_address")).strip():
		select_company_address(company, address)


def validate_company_gstin(value: str | None, state_code: str | None = None) -> str:
	from commera.taxes.tax_ids import validate_tax_id

	return validate_tax_id(value, is_gstin=True, state_code=state_code) if cstr(value).strip() else ""


def find_address_for_gstin(company: str, gstin: str) -> str | None:
	current = get_company_gst_address(company)
	addresses = [row for row in get_company_gst_addresses(company) if row["state_code"] == gstin[:2]]
	for is_match in (
		lambda row: row["gstin"] == gstin,
		lambda row: current and row["name"] == current["name"],
		lambda row: not row["gstin"],
	):
		if match := next((row["name"] for row in addresses if is_match(row)), None):
			return match
	return None


def sync_company_address(company: str, gstin: str | None, gst_category: str, address: str | None = None):
	current = get_company_gst_address(company)
	name = address or (current and current["name"])
	if not name:
		return
	doc = frappe.get_doc("Address", name)
	if (doc.gstin or None, doc.gst_category) != (gstin or None, gst_category):
		doc.update({"gstin": gstin or None, "gst_category": gst_category})
		doc.save()
	if not current or current["name"] != name:
		select_company_address(company, name)


def select_company_address(company: str, address: str):
	check_registration_permission(company)
	if not any(row["name"] == address for row in get_company_gst_addresses(company)):
		frappe.throw(_("That address does not belong to your business."))
	values = frappe.db.get_value("Company", company, ["gstin", "gst_category"], as_dict=True)
	doc = frappe.get_doc("Address", address)
	doc.check_permission("write")
	doc.is_your_company_address = 1
	doc.is_primary_address = 1
	if values.gstin and not doc.gstin:
		doc.update({"gstin": values.gstin, "gst_category": values.gst_category})
	clear_other_primary_company_addresses(company, doc.name)
	doc.save()


def clear_other_primary_company_addresses(company: str, keep: str | None = None):
	linked = frappe.get_all(
		"Dynamic Link",
		filters={"parenttype": "Address", "link_doctype": "Company", "link_name": company},
		pluck="parent",
	)
	if not linked:
		return
	others = [
		name
		for name in frappe.get_all(
			"Address", filters={"name": ["in", linked], "is_primary_address": 1}, pluck="name"
		)
		if name != keep
	]
	for name in others:
		frappe.has_permission("Address", "write", doc=name, throw=True)
		frappe.db.set_value("Address", name, "is_primary_address", 0)
		frappe.clear_document_cache("Address", name)


def get_address_fields(values: dict) -> dict:
	fields = {
		key: ", ".join(line.strip(" ,") for line in cstr(values.get(key)).splitlines() if line.strip(" ,"))
		for key in GST_ADDRESS_FIELDS
	}
	if not all(fields.values()):
		frappe.throw(_("Fill in the address, city, state, and PIN code."))
	return fields


def validate_new_registration(country: str, gstin: str, address: dict | None) -> dict:
	if not is_installed() or country != "India":
		frappe.throw(_("GST registration is only for stores in India with India Compliance."))
	from india_compliance.gst_india.overrides.address import validate

	fields = get_address_fields(address or {})
	gstin = validate_company_gstin(gstin, state_code=get_state_code(fields["state"]))
	validate(
		frappe.new_doc("Address", country=country, gstin=gstin, gst_category="Registered Regular", **fields)
	)
	return {"gstin": gstin, "gst_address": fields}


def save_company_address(company: str, values: dict) -> str:
	if not is_installed() or not is_indian_company(company):
		frappe.throw(_("A GST business address is only for stores in India."))
	check_registration_permission(company, create_address=True)
	fields = get_address_fields(values)
	company_gstin = frappe.db.get_value("Company", company, "gstin")
	gstin = validate_company_gstin(
		values.get("gstin") or company_gstin, state_code=get_state_code(fields["state"])
	)
	doc = frappe.new_doc("Address")
	doc.update(
		{
			"address_title": company,
			"address_type": "Billing",
			"country": "India",
			"is_your_company_address": 1,
			"is_primary_address": 1,
			**fields,
		}
	)
	doc.append("links", {"link_doctype": "Company", "link_name": company})
	if gstin:
		doc.update({"gstin": gstin, "gst_category": frappe.db.get_value("Company", company, "gst_category")})
	clear_other_primary_company_addresses(company)
	doc.insert()
	if gstin and gstin != company_gstin:
		save_registration(company, {"gstin": gstin})
	return doc.name


# HSN / SAC codes


def get_min_hsn_digits() -> int:
	return cint(frappe.db.get_single_value("GST Settings", "min_hsn_digits") or 6)


def get_suggested_hsns(hint: str | None = None, store_category: str | None = None) -> list[dict]:
	"""Curated codes ranked by a product title or category, then by the store's vertical."""
	if not is_installed():
		return []
	min_digits = get_min_hsn_digits()
	hint = cstr(hint).lower()
	vertical = cstr(
		store_category or frappe.db.get_single_value("Commera Settings", "store_category")
	).casefold()
	ranked = []
	for code, label, code_vertical, keywords in HSN_CATALOG:
		if len(code) < min_digits:
			continue
		if hint and any(word in hint for word in keywords):
			ranked.append((0, code, label))
		elif vertical and code_vertical.casefold() == vertical:
			ranked.append((1, code, label))
		elif not vertical:
			ranked.append((2, code, label))
	ranked.sort(key=lambda row: row[0])
	candidates = ranked[:6] or [(2, code, label) for code, label, _v, _k in HSN_CATALOG[:5]]
	existing = set(
		frappe.get_all("GST HSN Code", filters={"name": ["in", [row[1] for row in candidates]]}, pluck="name")
	)
	return [
		{"code": code, "label": label, "matched": rank == 0}
		for rank, code, label in candidates
		if code in existing
	]


def get_title_hsn(title: str | None, category: str | None) -> str | None:
	"""A code matched from the product's title or category, only ever offered as a suggestion."""
	matches = [row for row in get_suggested_hsns(f"{cstr(title)} {cstr(category)}") if row["matched"]]
	return matches[0]["code"] if matches else None


def get_category_hsn(item_group: str | None) -> str | None:
	if not item_group or not frappe.get_meta("Item Group").has_field("gst_hsn_code"):
		return None
	return frappe.db.get_value("Item Group", item_group, "gst_hsn_code") or None


def get_hsn_label(code: str | None) -> str:
	if not code:
		return ""
	curated = next((label for value, label, _v, _k in HSN_CATALOG if value == code), "")
	return curated or summarize_hsn_description(frappe.db.get_value("GST HSN Code", code, "description"))


def search_hsn_codes(query: str = "", hint: str | None = None, limit: int = 12) -> dict:
	if not is_installed():
		return {"suggestions": [], "results": []}
	suggestions = get_suggested_hsns(hint)
	term = cstr(query).strip()
	if not term:
		return {"suggestions": suggestions, "results": suggestions}
	min_digits = get_min_hsn_digits()
	results, seen = [], set()
	lowered = term.lower()
	curated = [
		code
		for code, label, _v, keywords in HSN_CATALOG
		if code.startswith(term) or lowered in label.lower() or any(lowered in word for word in keywords)
	]
	for code in frappe.get_all("GST HSN Code", filters={"name": ["in", curated or [""]]}, pluck="name"):
		seen.add(code)
		results.append({"code": code, "label": get_hsn_label(code)})
	hsn = frappe.qb.DocType("GST HSN Code")
	condition = hsn.name.like(f"{term}%")
	if not term.isdigit():
		condition = condition | hsn.description.like(f"%{term}%")
	rows = (
		frappe.qb.from_(hsn)
		.select(hsn.name, hsn.description)
		.where(condition & (Length(hsn.name) >= min_digits))
		.orderby(hsn.name)
		.limit(limit * 3)
		.run(as_dict=True)
	)
	for row in rows:
		if row.name not in seen:
			seen.add(row.name)
			results.append({"code": row.name, "label": summarize_hsn_description(row.description)})
	return {"suggestions": suggestions, "results": results[:limit]}


def summarize_hsn_description(raw: str | None) -> str:
	text = " ".join(cstr(raw).split())
	if not text:
		return ""
	return text[0].upper() + text[1:].lower() if text.isupper() else text


# Invoices


def get_invoice_gst_context(invoice) -> dict:
	"""Per-HSN breakup for the Commera Invoice, read from India Compliance's own print helper."""
	if not is_installed() or not invoice.get("company_gstin"):
		return {"hsn_breakup": [], "has_igst": False, "has_cess": False, "is_reverse_charge": False}
	from india_compliance.gst_india.utils.jinja import get_gst_breakup

	breakup = get_gst_breakup(invoice) or []
	conversion = flt(invoice.get("conversion_rate")) or 1.0
	rows = []
	for row in breakup:
		parts = {key: row.get(key) or {} for key in ("CGST", "SGST", "IGST")}
		rows.append(
			{
				"hsn": row.get("HSN/SAC") or row.get("Item") or "",
				"taxable_value": abs(flt(row.get("Taxable Amount"))) / conversion,
				"cess_amount": sum(
					abs(flt((row.get(key) or {}).get("tax_amount"))) for key in ("CESS", "CESS Non Advol")
				)
				/ conversion,
				**{
					f"{key.lower()}_{field}": (
						abs(flt(part.get("tax_amount"))) / conversion
						if field == "amount"
						else abs(flt(part.get("tax_rate")))
					)
					for key, part in parts.items()
					for field in ("rate", "amount")
				},
			}
		)
	return {
		"hsn_breakup": rows,
		"has_igst": any("IGST" in row for row in breakup),
		"has_cess": any(row["cess_amount"] for row in rows),
		"is_reverse_charge": bool(cint(invoice.get("is_reverse_charge"))),
	}


# GSTIN verification after an order is confirmed


def can_look_up_gstin() -> bool:
	if not is_installed():
		return False
	from india_compliance.gst_india.utils import is_autofill_party_info_enabled

	return bool(is_autofill_party_info_enabled())


def look_up_gstin(gstin: str) -> dict:
	"""India Compliance's lookup reuses its archived responses and returns {} when the portal fails."""
	from india_compliance.gst_india.utils.gstin_info import _get_gstin_info

	return dict(_get_gstin_info(gstin, throw_error=False) or {})


def get_gstin_profile(gstin: str) -> dict:
	gstin = validate_company_gstin(gstin)
	info = look_up_gstin(gstin) if can_look_up_gstin() else {}
	address = info.get("permanent_address") or {}
	lines = [address.get(key) for key in ("address_line1", "address_line2")]
	return {
		"gstin": gstin,
		"business_name": info.get("business_name") or "",
		"gst_category": info.get("gst_category") or "",
		"status": info.get("status") or "",
		"address": {
			"address_line1": ", ".join(line for line in lines if line),
			"city": address.get("city") or "",
			"state": next((state for state, code in get_state_numbers().items() if code == gstin[:2]), ""),
			"pincode": cstr(address.get("pincode")),
		},
	}
