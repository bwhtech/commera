import frappe
from frappe.utils.data import cint, cstr

from commera.orders.digital import needs_shipping
from commera.shipping.pickup import get_directions_url, get_pickup_addresses

PICKUP_STORE_FIELDS = (
	"address_line1",
	"address_line2",
	"city",
	"state",
	"pincode",
	"country",
	"phone",
)


def is_store_pickup(order) -> bool:
	return bool(cint(order.get("custom_is_store_pickup"))) and needs_shipping(order)


def get_pickup_store(order) -> dict | None:
	warehouse = cstr(order.get("custom_store"))
	if not warehouse or not is_store_pickup(order):
		return None
	return get_pickup_stores([warehouse])[warehouse]


def get_pickup_stores(warehouses: list[str]) -> dict[str, dict]:
	if not warehouses:
		return {}
	titles = dict(
		frappe.get_all(
			"Warehouse",
			filters={"name": ["in", warehouses]},
			fields=["name", "warehouse_name"],
			as_list=True,
		)
	)
	addresses = get_pickup_addresses(warehouses)
	hours = frappe.get_cached_value("Commera Settings", "Commera Settings", "working_hours") or ""
	return {
		warehouse: describe_pickup_store(
			titles.get(warehouse) or warehouse, addresses.get(warehouse) or {}, hours
		)
		for warehouse in warehouses
	}


def describe_pickup_store(title: str, address: dict, hours: str) -> dict:
	street = [address.get("address_line1"), address.get("address_line2")]
	city = [address.get("city"), address.get("state"), address.get("pincode")]
	lines = [", ".join([part for part in parts if part]) for parts in (street, city)]
	lines.append(address.get("country"))
	return {
		"title": address.get("address_title") or title,
		**{fieldname: address.get(fieldname) or "" for fieldname in PICKUP_STORE_FIELDS},
		"lines": [line for line in lines if line],
		"hours": hours,
		"directions_url": get_directions_url(address.get("custom_store_location")) or None,
	}
