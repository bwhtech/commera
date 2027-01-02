no_cache = True

import json

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.query_builder.functions import Cast, Coalesce
from pypika import CustomFunction, Order

from commera.customers.addresses import get_address_lines
from commera.localization import url
from commera.orders.access import get_shopper_order_condition
from commera.orders.payments import describe_payment_method
from commera.orders.returns import get_return_state
from commera.orders.totals import get_rounded_or_grand_total
from commera.sdk.lines import LineProducts
from commera.shipping.pickup import get_pickup_addresses
from commera.storefront.paging import get_current_page


def get_context(context):
	current_user = frappe.session.user
	if current_user == "Guest":
		raise frappe.PermissionError
	page = get_current_page()
	context.page_length = 6
	context.current_page = page
	total_count, orders = get_orders_list(
		page=page,
		page_length=context.page_length,
	)
	# Rendered with the page: a request per order kept a loading overlay up until the first one answered.
	for order in orders:
		order.return_state = get_return_state(frappe.get_doc("Sales Order", order.name))
	context.orders = orders
	context.total_count = total_count
	return_reasons = frappe.get_cached_value("Commera Settings", "Commera Settings", "reason_for_return")
	context.return_reasons = [
		{"name": return_reason.name, "display_name": return_reason.display_name}
		for return_reason in return_reasons
	]
	context.breadcrumbs = [
		{
			"label": _("My Account"),
			"href": url("/account/"),
		},
		{
			"label": _("Orders"),
			"href": "#",
		},
	]


def get_orders_list(order_id_list=None, page=1, page_length=6, owned_only=True):
	sales_order = DocType("Sales Order")
	sales_order_item = DocType("Sales Order Item")
	style_attribute_variant = DocType("Style Attribute Variant")
	color_size_item = DocType("Color Size Item")
	website_slideshow_item = DocType("Website Slideshow Item")
	item = DocType("Item")
	payment_entry = DocType("Payment Entry")
	payment_entry_reference = DocType("Payment Entry Reference")
	item_variant_attribute = DocType("Item Variant Attribute")
	is_postgres = frappe.db.db_type == "postgres"
	JSON_ARRAYAGG = CustomFunction("json_agg" if is_postgres else "JSON_ARRAYAGG", ["value"])

	first_image_query = (
		frappe.qb.from_(website_slideshow_item)
		.where(website_slideshow_item.parent == style_attribute_variant.name)
		.select(website_slideshow_item.image)
		.limit(1)
	)
	json_object_args = [
		"brand",
		item.brand,
		"item_name",
		item.item_name,
		"price",
		sales_order_item.amount,
		"image",
		first_image_query,
		"item_code",
		sales_order_item.item_code,
		"is_free_item",
		sales_order_item.is_free_item,
		"size",
		Coalesce(item_variant_attribute.attribute_value, color_size_item.size),
	]
	if is_postgres:
		# Postgres cannot infer types of untyped bound key parameters in variadic json_build_object().
		json_object_args = [
			Cast(arg, "TEXT") if index % 2 == 0 else arg for index, arg in enumerate(json_object_args)
		]
	num_keys = len(json_object_args) // 2
	arg_names = []
	for i in range(1, num_keys + 1):
		arg_names += [f"key{i}", f"value{i}"]
	JSON_OBJECT = CustomFunction("json_build_object" if is_postgres else "JSON_OBJECT", arg_names)
	base_query = (
		frappe.qb.from_(sales_order_item)
		.left_join(sales_order)
		.on(sales_order_item.parent == sales_order.name)
		.left_join(color_size_item)
		.on(sales_order_item.item_code == color_size_item.item_code)
		.left_join(style_attribute_variant)
		.on(color_size_item.parent == style_attribute_variant.name)
		.left_join(item)
		.on(item.name == style_attribute_variant.item_style)
		.left_join(item_variant_attribute)
		.on(
			(item_variant_attribute.parent == sales_order_item.item_code)
			& (item_variant_attribute.attribute == "Size")
		)
		.left_join(payment_entry_reference)
		.on(payment_entry_reference.reference_name == sales_order.name)
		.left_join(payment_entry)
		.on(payment_entry_reference.parent == payment_entry.name)
		.where(color_size_item.item_code.isnotnull())
	)
	if owned_only:
		base_query = base_query.where(get_shopper_order_condition(frappe.session.user))

	if order_id_list:
		base_query = base_query.where(sales_order.name.isin(order_id_list))

	total_count_query = base_query.select(sales_order.name).distinct()
	total_count = len(total_count_query.run(as_dict=True))

	paginated_query = (
		base_query.select(
			sales_order.name,
			sales_order.custom_ecommerce_status,
			sales_order.custom_ecommerce_payment_mode,
			sales_order.creation,
			sales_order.billing_status,
			sales_order.rounded_total,
			sales_order.currency,
			sales_order.grand_total,
			sales_order.disable_rounded_total,
			sales_order.total,
			sales_order.net_total,
			sales_order.total_taxes_and_charges,
			sales_order.rounding_adjustment,
			sales_order.shipping_rule,
			sales_order.shipping_address,
			sales_order.custom_is_store_pickup,
			sales_order.custom_store,
			JSON_ARRAYAGG(JSON_OBJECT(*json_object_args)).as_("items"),
		)
		.groupby(sales_order.name)
		.orderby(sales_order.creation, order=Order.desc)
		.limit(page_length)
		.offset((page - 1) * page_length)
	)

	orders = paginated_query.run(as_dict=True)
	for order in orders:
		order.payable_total = get_rounded_or_grand_total(order)
		order.payment_method = describe_payment_method(order.custom_ecommerce_payment_mode)
		order.shipping_address_line = (get_address_lines(order.shipping_address) or "").replace("\n", ", ")
	add_pickup_addresses(orders)
	add_line_titles(orders)
	return total_count, orders


def add_pickup_addresses(orders):
	addresses = get_pickup_addresses(list({order.custom_store for order in orders if order.custom_store}))
	for order in orders:
		address = addresses.get(order.custom_store) or frappe._dict()
		order.pickup_address_line_1 = address.address_line1
		order.pickup_address_line_2 = address.address_line2
		order.pickup_city = address.city
		order.pickup_state = address.state
		order.pickup_pincode = address.pincode
		order.pickup_phone = address.phone


def add_line_titles(orders):
	"""Give each order line a `title` in the request language. Lines stay a JSON string, as the pages parse it."""
	lines_by_order = {order.name: frappe.parse_json(order["items"]) or [] for order in orders}
	products = LineProducts([line["item_code"] for lines in lines_by_order.values() for line in lines])
	for order in orders:
		lines = lines_by_order[order.name]
		for line in lines:
			product = products.products.get(line["item_code"])
			line["title"] = (product and product.title) or line.get("item_name")
		order["items"] = json.dumps(lines)
