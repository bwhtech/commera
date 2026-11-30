import frappe
from frappe.utils import create_batch
from frappe.utils.data import cstr, flt

from commera.shipping.units import WEIGHT_IN_KG
from commera.utils import IN_CLAUSE_CHUNK_SIZE

DEFAULT_PARCEL_DIMENSIONS = {"length": 30.0, "width": 20.0, "height": 10.0}
PACKAGE_FIELDS = {
	"length": "custom_package_length",
	"width": "custom_package_width",
	"height": "custom_package_height",
}
SPEC_FIELDS = ["name", "variant_of", "weight_per_unit", "weight_uom", *PACKAGE_FIELDS.values()]


def get_shipping_specs(item_codes) -> dict[str, dict]:
	"""Each item's weight in kg and package size in cm, keyed by item code: the variant's own value, else
	its template's. 0 is unknown."""
	rows = get_spec_rows(item_codes)
	templates = get_spec_rows({row.variant_of for row in rows.values() if row.variant_of} - set(rows))
	templates.update(rows)
	return {
		item_code: {
			"variant_of": row.variant_of,
			**get_effective_specs(get_specs(row), get_specs(templates.get(row.variant_of))),
		}
		for item_code, row in rows.items()
	}


def get_spec_rows(item_codes) -> dict:
	return {
		cstr(row.name): row
		for chunk in create_batch(list(item_codes), IN_CLAUSE_CHUNK_SIZE)
		for row in frappe.get_all("Item", filters={"name": ["in", chunk]}, fields=SPEC_FIELDS)
	}


def get_effective_specs(own: dict, default: dict) -> dict:
	return {key: value or default.get(key, 0.0) for key, value in own.items()}


def get_specs(row) -> dict:
	if not row:
		return {}
	return {
		"weight": get_weight_in_kg(row),
		**{axis: flt(row.get(fieldname)) for axis, fieldname in PACKAGE_FIELDS.items()},
	}


def get_weight_in_kg(row) -> float:
	"""An unconvertible UOM counts as unknown, so the default weight applies."""
	factor = WEIGHT_IN_KG.get((row.weight_uom or "kg").strip().casefold())
	if factor is None:
		return 0.0
	return flt(row.weight_per_unit) * factor


def get_parcel_dimensions(specs: list[dict]) -> dict:
	"""One notional box for every item: the largest on each axis, an item of unknown size counting as the
	default box."""
	return {
		axis: max((spec.get(axis) or default for spec in specs), default=default)
		for axis, default in DEFAULT_PARCEL_DIMENSIONS.items()
	}
