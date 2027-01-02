import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_company_address
from frappe.utils.data import cint, cstr, flt, today

from commera.platform.compat import is_linked_to_party
from commera.platform.db import latest_committed_reads
from commera.platform.request_keys import lock_claim, save_claim_result
from commera.shipping.item_specs import get_parcel_dimensions, get_shipping_specs
from commera.shipping.providers import get_available_shipping_providers, get_provider, is_offline_provider

DEFAULT_ITEM_WEIGHT_KG = 0.5

ORDER_CHOICE_FIELDS = ("custom_shipping_provider", "custom_shipping_service_code", "custom_delivery_option")
DESCRIPTION_LENGTH = 140


@frappe.whitelist(methods=["POST"])
def create_shipment(delivery_note: str) -> str:
	source = frappe.get_doc("Delivery Note", delivery_note)
	source.check_permission("read")

	claim = lock_claim(["create_shipment", source.name])
	if existing := get_open_shipment(source.name, latest_shipment=claim.result):
		frappe.throw(
			_("Shipment {0} already covers Delivery Note {1}").format(
				frappe.bold(existing), frappe.bold(delivery_note)
			)
		)

	sales_order = get_sales_order(source)
	choice = get_order_choice(sales_order)
	validate_carrier_booking(choice)
	provider = choice.get("provider") or get_default_provider()
	if not provider:
		frappe.throw(_("No shipping provider is enabled, so this delivery cannot be booked."))

	shipment = new_shipment(
		source,
		origin=get_provider_pickup_address(provider) or source.company_address,
		delivery_address=source.shipping_address_name or source.customer_address,
	)
	shipment.update(
		{
			"custom_sales_order": sales_order,
			"custom_shipping_provider": provider,
			"custom_shipping_service": frappe.db.exists("Shipping Service", choice.get("delivery_option")),
			"custom_service_code": choice.get("service_code"),
		}
	)
	shipment.append("shipment_delivery_note", {"delivery_note": delivery_note})
	shipment.insert()
	save_claim_result(claim, shipment.name)
	return shipment.name


def new_shipment(source, origin: str | None, delivery_address: str | None):
	origin = origin or get_company_address(source.company).company_address
	if not origin:
		frappe.throw(_("Set an address for {0} to ship from.").format(frappe.bold(source.company)))
	link_address_to_company(origin, source.company)

	return frappe.get_doc(
		{
			"doctype": "Shipment",
			"pickup_from_type": "Company",
			"pickup_company": source.company,
			"pickup_address_name": origin,
			"delivery_to_type": "Customer",
			"delivery_customer": source.customer,
			"delivery_address_name": delivery_address,
			"pickup_date": today(),
			"description_of_content": describe_contents(source),
			"value_of_goods": flt(source.base_grand_total),
			"custom_currency": source.currency,
			"shipment_parcel": build_parcels(source),
		}
	)


def link_address_to_company(address: str, company: str):
	if is_linked_to_party("Address", address, "Company", company):
		return
	address_doc = frappe.get_doc("Address", address)
	address_doc.append("links", {"link_doctype": "Company", "link_name": company})
	address_doc.save(ignore_permissions=True)


def describe_contents(source) -> str:
	names = ", ".join(dict.fromkeys(cstr(row.item_name) for row in source.items))
	return names[:DESCRIPTION_LENGTH] or _("Goods")


def validate_carrier_booking(choice: dict):
	delivery_option = choice.get("delivery_option")
	if not delivery_option or choice.get("provider"):
		return
	service = frappe.db.get_value("Shipping Service", delivery_option, ["name", "provider"], as_dict=True)
	if service and is_offline_provider(service.provider):
		frappe.throw(
			_("{0} is delivered by the store, so there is no carrier to book.").format(
				frappe.bold(delivery_option)
			)
		)


def get_open_shipment(delivery_note: str, latest_shipment: str | None) -> str | None:
	if latest_shipment and is_shipment_open(latest_shipment, delivery_note):
		return latest_shipment
	shipments = frappe.get_all(
		"Shipment",
		filters=[["docstatus", "<", 2], ["Shipment Delivery Note", "delivery_note", "=", delivery_note]],
		pluck="name",
		limit=1,
	)
	return shipments[0] if shipments else None


def is_shipment_open(shipment: str, delivery_note: str) -> bool:
	# Locking reads: a plain one misses a shipment committed while this request waited for its claim.
	with latest_committed_reads():
		return bool(
			frappe.db.get_value(
				"Shipment", {"name": shipment, "docstatus": ["<", 2]}, "name", for_update=True
			)
			and frappe.db.get_value(
				"Shipment Delivery Note",
				{"parent": shipment, "delivery_note": delivery_note},
				"name",
				for_update=True,
			)
		)


def get_sales_order(delivery_note) -> str | None:
	for item in delivery_note.items:
		if item.against_sales_order:
			return item.against_sales_order
	return None


def get_order_choice(sales_order: str | None) -> dict:
	if not sales_order:
		return {}

	meta = frappe.get_meta("Sales Order")
	fields = [field for field in ORDER_CHOICE_FIELDS if meta.has_field(field)]
	if not fields:
		return {}

	values = frappe.db.get_value("Sales Order", sales_order, fields, as_dict=True) or {}
	return {
		"provider": values.get("custom_shipping_provider"),
		"service_code": values.get("custom_shipping_service_code"),
		"delivery_option": values.get("custom_delivery_option"),
	}


def get_default_provider() -> str | None:
	providers = [
		provider for provider in get_available_shipping_providers() if not is_offline_provider(provider)
	]
	return providers[0] if providers else None


def get_provider_pickup_address(provider: str) -> str | None:
	return get_provider(provider).get("pickup_address")


def build_parcels(delivery_note) -> list[dict]:
	specs = get_shipping_specs({cstr(row.item_code) for row in delivery_note.items})
	return [
		{
			**get_parcel_dimensions(list(specs.values())),
			"weight": get_delivery_weight(delivery_note, specs),
			"count": 1,
		}
	]


def get_delivery_weight(delivery_note, specs: dict) -> float:
	total = 0.0
	for row in delivery_note.items:
		unit_weight = specs.get(cstr(row.item_code), {}).get("weight") or DEFAULT_ITEM_WEIGHT_KG
		total += abs(flt(row.total_weight)) or abs(flt(row.qty)) * unit_weight
	return flt(total, 3) or DEFAULT_ITEM_WEIGHT_KG
