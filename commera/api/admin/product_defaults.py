import frappe
from frappe import _
from frappe.utils.data import cstr, flt

from commera.api.variant_pricing import (
	get_base_price_rows_by_key,
	get_selling_price_lists,
	get_size_item_codes,
	get_size_prices,
	remove_item_prices,
	set_default_prices,
)
from commera.plugin_events import add_changed_products
from commera.shipping.item_specs import PACKAGE_FIELDS, get_spec_rows, get_specs

KG_UOM = "Kg"


def get_product_defaults(item_template: str | int) -> dict:
	"""What every variant of the product uses unless it has its own: both rates, the weight in kg and the
	package size in cm. An empty default is None."""
	item_template = cstr(item_template)
	prices = get_size_prices([item_template]).get(item_template, {})
	specs = get_specs(get_spec_rows([item_template]).get(item_template))
	return {
		"default_rate": prices.get("default_rate"),
		"sale_rate": prices.get("sale_rate"),
		**{key: value or None for key, value in specs.items()},
	}


@frappe.whitelist(methods=["POST"])
def set_product_defaults(
	item_template: str,
	default_rate: float | str | None = None,
	sale_rate: float | str | None = None,
	weight: float | str | None = None,
	length: float | str | None = None,
	width: float | str | None = None,
	height: float | str | None = None,
) -> dict:
	"""A value left out stays as it is; 0 clears it, so the variants without their own have none."""
	frappe.has_permission("Item", doc=item_template, ptype="write", throw=True)
	if frappe.db.get_value("Item", item_template, "has_variants") != 1:
		frappe.throw(_("{0} is not a product with variants").format(item_template))

	sizes = {"weight": weight, "length": length, "width": width, "height": height}
	if any(flt(value) < 0 for value in sizes.values()):
		frappe.throw(_("Weight and package size cannot be negative."))

	if default_rate is not None or sale_rate is not None:
		set_default_prices(item_template, default_rate, sale_rate)
	if any(value is not None for value in sizes.values()):
		set_package_defaults(item_template, sizes)
	return get_product_defaults(item_template)


def set_package_defaults(item_template: str, sizes: dict) -> None:
	template = frappe.get_doc("Item", item_template)
	inherited_weight = (flt(template.weight_per_unit), template.weight_uom)
	if sizes["weight"] is not None:
		template.weight_per_unit = flt(sizes["weight"])
		template.weight_uom = KG_UOM if frappe.db.exists("UOM", KG_UOM) else None
	for axis, fieldname in PACKAGE_FIELDS.items():
		if sizes[axis] is not None:
			template.set(fieldname, flt(sizes[axis]))
	# ERPNext would copy the template's weight onto every variant, overrides included.
	template.flags.dont_update_variants = True
	template.save()

	if sizes["weight"] is not None:
		set_inherited_weights(template, inherited_weight)


def set_inherited_weights(template, inherited_weight: tuple) -> None:
	"""ERPNext copies the template's weight onto a variant as it creates it, so a variant still holding
	the old default inherits it: it follows the new one."""
	weight, uom = inherited_weight
	if not weight or (weight, uom) == (flt(template.weight_per_unit), template.weight_uom):
		return
	frappe.db.set_value(
		"Item",
		{"variant_of": template.name, "weight_per_unit": weight, "weight_uom": uom or ("is", "not set")},
		{"weight_per_unit": template.weight_per_unit, "weight_uom": template.weight_uom},
	)


@frappe.whitelist(methods=["POST"])
def remove_variant_price(style_attribute_variant: str) -> dict:
	"""Use the product default: remove the option's own prices from every size under it."""
	variant = frappe.get_doc("Style Attribute Variant", style_attribute_variant)
	variant.check_permission("write")
	defaults = get_product_defaults(variant.item_style)
	if not (defaults["default_rate"] or defaults["sale_rate"]):
		frappe.throw(_("Set a default price on the product first."))

	item_codes = get_size_item_codes(variant.item_style, [variant.name])
	own_prices = get_base_price_rows_by_key(item_codes, list(get_selling_price_lists()))
	removed = remove_item_prices([row.price_name for row in own_prices.values()])
	if removed:
		add_changed_products([variant.item_style], "price")
	return {"updated": removed}
