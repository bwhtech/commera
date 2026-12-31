import frappe
from frappe.utils import create_batch
from frappe.utils.data import cstr, flt

from commera.platform.store_config import IN_CLAUSE_CHUNK_SIZE
from commera.shipping.units import WEIGHT_IN_KG

DEFAULT_PARCEL_DIMENSIONS = {"length": 30.0, "width": 20.0, "height": 10.0}
PACKAGE_FIELDS = {
	"length": "custom_package_length",
	"width": "custom_package_width",
	"height": "custom_package_height",
}
SPEC_FIELDS = ["name", "variant_of", "weight_per_unit", "weight_uom", *PACKAGE_FIELDS.values()]
SPEC_KEYS = ("weight", *PACKAGE_FIELDS)
KG_UOM = "Kg"


def get_shipping_specs(item_codes) -> dict[str, dict]:
	return {
		cstr(row.name): {"variant_of": row.variant_of, **get_specs(row)}
		for chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE)
		for row in frappe.get_all("Item", filters={"name": ["in", chunk]}, fields=SPEC_FIELDS)
	}


def get_specs(row) -> dict:
	return {
		"weight": get_weight_in_kg(row),
		**{axis: flt(row.get(fieldname)) for axis, fieldname in PACKAGE_FIELDS.items()},
	}


def get_weight_in_kg(row) -> float:
	factor = WEIGHT_IN_KG.get((row.weight_uom or "kg").strip().casefold())
	if factor is None:
		return 0.0
	return flt(row.weight_per_unit) * factor


def get_shared_specs(specs) -> dict:
	shared = {}
	for key in SPEC_KEYS:
		values = {spec.get(key) for spec in specs}
		if len(values) == 1 and (value := values.pop()):
			shared[key] = value
	return shared


def save_package_specs(item_codes: list, specs: dict) -> None:
	values = {PACKAGE_FIELDS[axis]: flt(specs[axis]) for axis in PACKAGE_FIELDS if axis in specs}
	if "weight" in specs:
		values["weight_per_unit"] = flt(specs["weight"])
		values["weight_uom"] = KG_UOM if frappe.db.exists("UOM", KG_UOM) else None
	if not item_codes or not values:
		return
	for chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE):
		frappe.db.set_value("Item", {"name": ["in", chunk]}, values)


def get_parcel_dimensions(specs: list[dict]) -> dict:
	return {
		axis: max((spec.get(axis) or default for spec in specs), default=default)
		for axis, default in DEFAULT_PARCEL_DIMENSIONS.items()
	}
