import frappe
from frappe import _
from frappe.utils import fmt_money

STANDARD_DELIVERY_OPTION = "Standard Delivery"


def create_item_attributes():
	"""Create Item Attributes for variants"""
	print("  - Creating Item Attributes...")

	# Color attribute
	ensure_attribute_values(
		"Color",
		[
			("Red", "RED"),
			("Blue", "BLU"),
			("Black", "BLK"),
			("White", "WHT"),
			("Green", "GRN"),
			("Navy", "NVY"),
			("Gray", "GRY"),
		],
	)

	# Size attribute
	ensure_attribute_values(
		"Size",
		[
			("XS", "XS"),
			("S", "S"),
			("M", "M"),
			("L", "L"),
			("XL", "XL"),
			("XXL", "XXL"),
		],
	)


def ensure_attribute_values(attribute_name, values, numeric=False):
	"""Ensure an Item Attribute exists with all required values"""

	if not frappe.db.exists("Item Attribute", attribute_name):
		# Create new attribute
		attr = frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": attribute_name,
				"numeric_values": 1 if numeric else 0,
				"item_attribute_values": [{"attribute_value": val, "abbr": abbr} for val, abbr in values],
			}
		)
		attr.insert(ignore_permissions=True)
		# nosemgrep: frappe-manual-commit  # installer script, runs outside a request
		frappe.db.commit()
		print(f"    ✓ {attribute_name} attribute created")
	else:
		# Not updated: a changed abbreviation collides with the existing attribute values.
		print(f"    • {attribute_name} attribute already exists")


def save_standard_delivery_option(
	flat_charge: float, free_shipping_above: float, currency: str
) -> str | None:
	"""The delivery option the store's Shipping Rule bands price; created once, then left to the merchant."""
	if frappe.db.exists("Shipping Service", STANDARD_DELIVERY_OPTION):
		return STANDARD_DELIVERY_OPTION

	threshold = fmt_money(free_shipping_above, precision=0, currency=currency)
	service = frappe.new_doc("Shipping Service")
	service.title = STANDARD_DELIVERY_OPTION
	service.enabled = 1
	service.description = f"Delivered in 3-5 business days. Free on orders over {threshold}."
	service.backup_charge = flat_charge
	service.insert(ignore_permissions=True)
	return service.name


def ensure_warehouse_exists():
	"""Ensure a warehouse exists for demo data"""
	# Try to find existing non-group warehouse
	warehouse = frappe.db.get_value("Warehouse", {"is_group": 0}, "name")

	if warehouse:
		return warehouse

	# Get company
	company = frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")

	if not company:
		frappe.throw(_("Please create a Company first before running demo data"))

	# Create default warehouse
	company_abbr = frappe.db.get_value("Company", company, "abbr")
	warehouse_name = f"Stores - {company_abbr}"

	if not frappe.db.exists("Warehouse", warehouse_name):
		warehouse = frappe.get_doc(
			{"doctype": "Warehouse", "warehouse_name": "Stores", "company": company, "is_group": 0}
		)
		warehouse.insert(ignore_permissions=True)
		print(f"    ✓ Warehouse '{warehouse_name}' created")
		return warehouse.name

	return warehouse_name


def configure_commera_settings():
	"""Configure Commera Settings"""
	print("  - Configuring Commera Settings...")

	# Ensure warehouse exists
	warehouse = ensure_warehouse_exists()

	# Get or create settings
	if frappe.db.exists("Commera Settings", "Commera Settings"):
		settings = frappe.get_doc("Commera Settings", "Commera Settings")
	else:
		settings = frappe.get_doc({"doctype": "Commera Settings"})

	# Configure settings
	settings.company = frappe.defaults.get_user_default("Company") or frappe.db.get_value(
		"Company", {}, "name"
	)
	settings.default_price_list = "Standard Selling"
	settings.sale_price_list = "Sale Price List"
	settings.ecommerce_warehouse = warehouse
	settings.shipping_rule = (
		"Standard Shipping" if frappe.db.exists("Shipping Rule", "Standard Shipping") else None
	)
	settings.return_period = 30
	settings.cod_enabled = 1
	settings.cod_charge = 5.00
	settings.cod_charge_applicable_below = 100.00

	# Return reasons
	if not settings.reason_for_return:
		reasons = ["Wrong Size", "Wrong Color", "Defective Product", "Not as Described", "Changed Mind"]
		for reason_text in reasons:
			settings.append("reason_for_return", {"display_name": reason_text})

	settings.save(ignore_permissions=True)
	print("    ✓ Commera Settings configured")


def create_configurator(template_name, product_data):
	"""Create Style Attribute Configurator"""

	# Check if configurator exists
	existing = frappe.db.get_value("Style Attribute Configurator", {"item_template": template_name}, "name")

	if existing:
		print(f"    • Configurator for '{template_name}' already exists")
		return frappe.get_doc("Style Attribute Configurator", existing)

	configurator = frappe.get_doc(
		{"doctype": "Style Attribute Configurator", "item_template": template_name, "item_attribute": "Color"}
	)

	configurator.insert(ignore_permissions=True)
	print(f"    ✓ Configurator created for '{template_name}'")
	return configurator


def create_item_price(item_code, price_list, rate):
	"""Create item price"""
	if not frappe.db.exists("Item Price", {"item_code": item_code, "price_list": price_list}):
		price = frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": price_list,
				"price_list_rate": rate,
			}
		)
		price.insert(ignore_permissions=True)


def get_root_item_group():
	"""Find or create the root item group"""
	# Try to find existing root item group (parent_item_group is null)
	root_groups = frappe.get_all(
		"Item Group", filters={"parent_item_group": ["in", ["", None]]}, fields=["name"], limit=1
	)

	if root_groups:
		return root_groups[0].name

	# If no root exists, create "All Item Groups"
	root_name = "All Item Groups"
	if not frappe.db.exists("Item Group", root_name):
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": root_name,
				"is_group": True,
				"parent_item_group": "",
				"custom_displayname": root_name,
			}
		).insert(ignore_permissions=True)

	return root_name
