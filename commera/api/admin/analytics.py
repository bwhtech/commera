# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Analytics Settings read/write (System Manager only), plus the Revenue/Inventory/Storefront reports.
The reports reuse analytics_dashboard's session/conversion and is_webshop_order (drafts count) definitions."""

import frappe
from frappe.query_builder import Order
from frappe.query_builder.functions import Coalesce, Count, DateFormat, Max, NullIf, Sum
from frappe.utils.data import (
	add_days,
	add_months,
	cint,
	cstr,
	date_diff,
	flt,
	formatdate,
	get_first_day,
	getdate,
)

from commera.analytics.queries import (
	FUNNEL_STAGES,
	get_funnel,
	get_gift_card_order_exclusions,
	get_gift_card_returned_amounts,
	get_gift_card_window_summary,
	get_landing_pages,
	get_merchandise_order_refund,
	get_merchandise_order_revenue,
	get_period_kpis,
	get_previous_window,
	get_rate,
	get_stock_movement,
	get_window,
	in_window,
	is_provider_configured,
)
from commera.api.admin.settings import coerce_field_value
from commera.catalog.pricing import get_default_rates, get_item_templates_by_item_code
from commera.discounts.allocations import get_allocations
from commera.platform.roles import COMMERA_ADMIN
from commera.platform.store_config import get_store_currency

ANALYTICS_SETTINGS_DOCTYPE = "Analytics Settings"

PLAIN_FIELDS = (
	"enable_first_party",
	"enable_ga4",
	"ga4_measurement_id",
	"ga4_property_id",
	"enable_facebook",
	"fb_pixel_id",
)

# Never leave the server. The client only ever learns whether each one holds a value.
SECRET_FIELDS = ("ga4_service_account_json", "fb_access_token")

SCRIPT_FIELDS = ("title", "enabled", "script")

TOP_DISCOUNTS_LIMIT = 5


def get_analytics_settings_doc():
	frappe.only_for("System Manager")
	return frappe.get_cached_doc(ANALYTICS_SETTINGS_DOCTYPE)


def format_custom_tracking_scripts(settings):
	return [
		{fieldname: row.get(fieldname) for fieldname in SCRIPT_FIELDS}
		for row in settings.custom_tracking_scripts
	]


@frappe.whitelist()
@frappe.read_only()
def get_analytics_settings():
	"""Everything the Analytics tab renders. Secrets are reported as set/not-set, never returned."""
	return read_analytics_settings()


def read_analytics_settings():
	settings = get_analytics_settings_doc()

	data = {fieldname: settings.get(fieldname) for fieldname in PLAIN_FIELDS}
	for fieldname in SECRET_FIELDS:
		data[f"{fieldname}_is_set"] = bool(settings.get_password(fieldname, raise_exception=False))

	data["ga4_configured"] = is_provider_configured("ga4", settings)
	data["meta_configured"] = is_provider_configured("meta", settings)
	data["custom_tracking_scripts"] = format_custom_tracking_scripts(settings)
	return data


def apply_secret_values(settings, values, cleared_fieldnames):
	# A blank secret keeps the stored one: save_passwords() recognises Frappe's mask.
	for fieldname in SECRET_FIELDS:
		if fieldname in cleared_fieldnames:
			settings.set(fieldname, "")
			continue
		new_secret = cstr(values.get(fieldname) or "").strip()
		if new_secret:
			settings.set(fieldname, new_secret)


def apply_custom_tracking_scripts(settings, rows):
	settings.set("custom_tracking_scripts", [])
	for row in rows:
		title = cstr(row.get("title") or "").strip()
		script = cstr(row.get("script") or "").strip()
		if not title or not script:
			frappe.throw(frappe._("Every tracking script needs a title and a snippet"))
		settings.append(
			"custom_tracking_scripts",
			{"title": title, "enabled": cint(row.get("enabled")), "script": script},
		)


@frappe.whitelist(methods=["POST"])
def save_analytics_settings(**kwargs):
	frappe.only_for("System Manager")

	meta = frappe.get_meta(ANALYTICS_SETTINGS_DOCTYPE)
	settings = frappe.get_doc(ANALYTICS_SETTINGS_DOCTYPE)

	for fieldname in PLAIN_FIELDS:
		if fieldname not in kwargs:
			continue
		docfield = meta.get_field(fieldname)
		settings.set(fieldname, coerce_field_value(docfield.fieldtype, kwargs[fieldname]))

	cleared_fieldnames = set(frappe.parse_json(kwargs.get("cleared_secrets") or "[]"))
	unknown_secrets = cleared_fieldnames - set(SECRET_FIELDS)
	if unknown_secrets:
		frappe.throw(frappe._("Not an analytics secret: {0}").format(", ".join(sorted(unknown_secrets))))
	apply_secret_values(settings, kwargs, cleared_fieldnames)

	if "custom_tracking_scripts" in kwargs:
		apply_custom_tracking_scripts(settings, frappe.parse_json(kwargs["custom_tracking_scripts"]) or [])

	settings.save()
	frappe.clear_document_cache(ANALYTICS_SETTINGS_DOCTYPE)
	return read_analytics_settings()


# Report screens: /analytics/revenue, /analytics/inventory, /analytics/storefront
# ---------------------------------------------------------------------------

REPORT_MONTHS_DEFAULT = 12
INVENTORY_VELOCITY_LIMIT = 6
DEAD_STOCK_LIMIT = 6
TOP_PAGES_LIMIT = 5


def report_window(months, days):
	if days in (7, 30):
		today = getdate()
		return add_days(today, 1 - days), today, days
	start, today, _months = month_window(min(max(cint(months) or REPORT_MONTHS_DEFAULT, 1), 36))
	return start, today, 0


def month_key(date_value):
	return period_key(date_value, 0)


def period_key(date_value, days):
	return getdate(date_value).strftime("%Y-%m-%d" if days else "%Y-%m")


def period_label(key, days):
	return formatdate(key, "d MMM") if days else formatdate(f"{key}-01", "MMM yy")


def report_buckets(start, today, days):
	if not days:
		return build_month_buckets(start, today)
	return [period_key(add_days(start, index), days) for index in range(days)]


def report_dates(start, today):
	return {
		"from": str(start),
		"to": str(today),
		"label": f"{formatdate(start, 'd MMM yyyy')} \u2013 {formatdate(today, 'd MMM yyyy')}",
	}


def month_window(months):
	"""The trailing N calendar months, inclusive of the current one."""
	months = cint(months) or REPORT_MONTHS_DEFAULT
	today = getdate()
	start = get_first_day(add_months(today, -(months - 1)))
	return start, today, months


def build_month_buckets(start, today):
	buckets = {}
	month = start
	while month <= today:
		buckets[month.strftime("%Y-%m")] = month
		month = add_months(month, 1)
	return buckets


def get_refund_totals_by_order(order_names, orders=None):
	"""Reuse order allocations. A manual refund can have no invoice reference at all."""
	from commera.api.admin.customer_payments import get_permitted_payment_names, is_settled_refund
	from commera.api.admin.orders import read_paid_orders

	if not order_names:
		return {}
	paid = read_paid_orders(order_names, orders=orders, permitted_payments=get_permitted_payment_names())
	totals = {name: row.base_refunded for name, row in paid.items() if row.base_refunded}
	matched = {refund["name"] for row in paid.values() for refund in row.refunds}

	sales_invoice_item = frappe.qb.DocType("Sales Invoice Item")
	invoice_rows = (
		frappe.qb.from_(sales_invoice_item)
		.select(sales_invoice_item.sales_order, sales_invoice_item.parent)
		.distinct()
		.where(sales_invoice_item.sales_order.isin(order_names))
		.run()
	)
	if not invoice_rows:
		return totals
	invoice_names = {invoice for order, invoice in invoice_rows}

	sales_invoice = frappe.qb.DocType("Sales Invoice")
	payment_entry_reference = frappe.qb.DocType("Payment Entry Reference")
	payment_entry = frappe.qb.DocType("Payment Entry")
	refund_rows = (
		frappe.qb.from_(payment_entry_reference)
		.join(payment_entry)
		.on(payment_entry_reference.parent == payment_entry.name)
		.join(sales_invoice)
		.on(
			(payment_entry_reference.reference_doctype == "Sales Invoice")
			& (payment_entry_reference.reference_name == sales_invoice.name)
		)
		.select(sales_invoice.name, Sum(payment_entry_reference.allocated_amount))
		.where(sales_invoice.name.isin(list(invoice_names)))
		.where(sales_invoice.docstatus == 1)
		.where(payment_entry.docstatus == 1)
		.where(payment_entry.payment_type == "Pay")
		.where(payment_entry.name.isin(get_permitted_payment_names()))
		.where(is_settled_refund(payment_entry))
		.where(payment_entry.name.notin(list(matched) or [""]))
		.groupby(sales_invoice.name)
		.run()
	)

	if refund_rows:
		# Include every line in the denominator, even when only one order falls in this period.
		items = (
			frappe.qb.from_(sales_invoice_item)
			.select(
				sales_invoice_item.parent, sales_invoice_item.sales_order, sales_invoice_item.base_net_amount
			)
			.where(sales_invoice_item.parent.isin([name for name, amount in refund_rows]))
			.run()
		)
		allocate_invoice_refunds(totals, set(order_names), dict(refund_rows), items)
	return totals


def allocate_invoice_refunds(totals, order_names, amounts, items):
	bases = {}
	for invoice, _order, net in items:
		bases[invoice] = bases.get(invoice, 0.0) + abs(flt(net))
	for invoice, order, net in items:
		if order in order_names and bases[invoice]:
			share = abs(flt(net)) / bases[invoice]
			totals[order] = totals.get(order, 0.0) + flt(amounts[invoice]) * share


def read_window_totals(from_date, to_date):
	"""Revenue/orders/refunds for a plain date window - the "previous period" half of the Revenue report's
	comparison, kept out of the monthly series so the series carries no throwaway extra bucket."""
	from commera.orders.queries import get_permitted_orders_query, is_webshop_order

	sales_order = frappe.qb.DocType("Sales Order")
	rows = (
		get_permitted_orders_query([sales_order.name, sales_order.base_grand_total, sales_order.docstatus])
		.where(is_webshop_order(sales_order))
		.where(sales_order.transaction_date >= from_date)
		.where(sales_order.transaction_date <= to_date)
		.run(as_dict=True)
	)
	order_names = [row.name for row in rows]
	exclusions = get_gift_card_order_exclusions(order_names)
	gift_card_returned = get_gift_card_returned_amounts(list(exclusions))
	refunds_by_order = get_refund_totals_by_order(order_names, orders=rows)
	revenue, orders, refunds = 0.0, 0, 0.0
	for row in rows:
		order_revenue, is_merchandise = get_merchandise_order_revenue(row, exclusions)
		if not is_merchandise:
			continue
		revenue += order_revenue
		orders += 1
		refunds += get_merchandise_order_refund(
			row.name,
			refunds_by_order.get(row.name, 0.0),
			order_revenue,
			is_merchandise,
			exclusions,
			gift_card_returned,
		)
	return {"revenue": revenue, "orders": orders, "refunds": refunds, "net_sales": revenue - refunds}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_revenue_report(months: int = REPORT_MONTHS_DEFAULT, days: int = 0):
	"""Monthly revenue/orders/discounts/refunds for the trailing N months, plus a vs-previous comparison.
	Reuses orders.is_webshop_order, so drafts count as real sales here as on the Home screen and Orders list."""
	frappe.only_for(("System Manager", COMMERA_ADMIN))
	from commera.orders.queries import get_permitted_orders_query, is_webshop_order

	start, today, days = report_window(months, days)
	buckets = report_buckets(start, today, days)
	previous_start = add_days(start, -date_diff(today, start) - 1)

	sales_order = frappe.qb.DocType("Sales Order")
	all_order_rows = (
		get_permitted_orders_query(
			[
				sales_order.name,
				sales_order.transaction_date,
				sales_order.base_grand_total,
				sales_order.base_discount_amount,
				sales_order.currency,
				sales_order.conversion_rate,
				sales_order.docstatus,
				sales_order.custom_discount_allocations,
			]
		)
		.where(is_webshop_order(sales_order))
		.where(sales_order.transaction_date >= previous_start)
		.where(sales_order.transaction_date <= today)
		.run(as_dict=True)
	)
	order_rows = []
	previous_rows = []
	for row in all_order_rows:
		if getdate(row.transaction_date) >= start:
			order_rows.append(row)
		else:
			previous_rows.append(row)
	orders_by_name = {row.name: row for row in all_order_rows}
	exclusions = get_gift_card_order_exclusions(list(orders_by_name))
	gift_card_returned = get_gift_card_returned_amounts(list(exclusions))
	refunds_by_order = get_refund_totals_by_order(list(orders_by_name), orders=orders_by_name)

	series_by_month = {
		key: {"revenue": 0.0, "orders": 0, "discounts": 0.0, "refunds": 0.0} for key in buckets
	}
	merchandise_order_rows = []
	for row in order_rows:
		order_revenue, is_merchandise = get_merchandise_order_revenue(row, exclusions)
		if not is_merchandise:
			continue
		merchandise_order_rows.append(row)
		key = period_key(row.transaction_date, days)
		bucket = series_by_month.setdefault(
			key, {"revenue": 0.0, "orders": 0, "discounts": 0.0, "refunds": 0.0}
		)
		bucket["revenue"] += order_revenue
		bucket["orders"] += 1
		bucket["discounts"] += get_base_discount_given(row)
		bucket["refunds"] += get_merchandise_order_refund(
			row.name,
			refunds_by_order.get(row.name, 0.0),
			order_revenue,
			is_merchandise,
			exclusions,
			gift_card_returned,
		)

	series = []
	for key in sorted(series_by_month):
		bucket = series_by_month[key]
		revenue, orders, refunds = bucket["revenue"], bucket["orders"], bucket["refunds"]
		series.append(
			{
				"month": key,
				"label": period_label(key, days),
				"revenue": revenue,
				"orders": orders,
				"aov": round(revenue / orders, 2) if orders else 0.0,
				"discounts": bucket["discounts"],
				"refunds": refunds,
				"net_sales": round(revenue - refunds, 2),
			}
		)

	total_revenue = sum(row["revenue"] for row in series)
	total_orders = sum(row["orders"] for row in series)
	total_refunds = sum(row["refunds"] for row in series)
	total_net_sales = round(total_revenue - total_refunds, 2)

	previous = {"revenue": 0.0, "orders": 0, "refunds": 0.0}
	for row in previous_rows:
		order_revenue, is_merchandise = get_merchandise_order_revenue(row, exclusions)
		if not is_merchandise:
			continue
		previous["revenue"] += order_revenue
		previous["orders"] += 1
		previous["refunds"] += get_merchandise_order_refund(
			row.name,
			refunds_by_order.get(row.name, 0.0),
			order_revenue,
			is_merchandise,
			exclusions,
			gift_card_returned,
		)
	previous_net_sales = round(previous["revenue"] - previous["refunds"], 2)

	return {
		"currency": get_store_currency(),
		"period": report_dates(start, today),
		"months": series,
		"stats": {
			"revenue": {"value": total_revenue, "previous": previous["revenue"]},
			"net_sales": {"value": total_net_sales, "previous": previous_net_sales},
			"orders": {"value": total_orders, "previous": previous["orders"]},
			"aov": {
				"value": round(total_revenue / total_orders, 2) if total_orders else 0.0,
				"previous": round(previous["revenue"] / previous["orders"], 2) if previous["orders"] else 0.0,
			},
			"refunds": {"value": total_refunds, "previous": previous["refunds"]},
		},
		"discounts": get_discount_summary(merchandise_order_rows),
		"gift_cards": get_gift_card_window_summary(start, add_days(today, 1)),
	}


def get_discount_summary(order_rows) -> dict:
	given, orders, by_label = 0.0, 0, {}
	for row in order_rows:
		allocations = get_allocations(row)
		if not allocations:
			continue
		orders += 1
		labels_on_order = set()
		for allocation in allocations:
			amount = get_base_allocation_amount(row, allocation)
			label = allocation.get("code") or allocation.get("title")
			given += amount
			entry = by_label.setdefault(label, {"label": label, "given": 0.0, "orders": 0})
			entry["given"] += amount
			if label not in labels_on_order:
				entry["orders"] += 1
				labels_on_order.add(label)
	top = sorted(by_label.values(), key=lambda entry: entry["given"], reverse=True)[:TOP_DISCOUNTS_LIMIT]
	return {
		"given": flt(given, 2),
		"orders": orders,
		"top": [{**entry, "given": flt(entry["given"], 2)} for entry in top],
	}


def get_base_discount_given(row) -> float:
	# Codes, plus what ERPNext gave on its own (a Pricing Rule, staff's Additional Discount) beyond the order code.
	allocations = get_allocations(row)
	codes = sum(get_base_allocation_amount(row, allocation) for allocation in allocations)
	order_codes = sum(
		get_base_allocation_amount(row, allocation)
		for allocation in allocations
		if allocation.get("discount_class") == "Order"
	)
	return codes + max(flt(row.base_discount_amount) - order_codes, 0)


def get_base_allocation_amount(row, allocation: dict) -> float:
	return flt(allocation.get("amount")) * (flt(row.conversion_rate) or 1)


def get_item_sales(from_date, to_date, item_codes):
	"""units/revenue/last-sold per sellable size, one aggregate query regardless of scope. from_date=None
	scans the size's whole history ("last sold, ever"); drafts count - see is_webshop_order."""
	if not item_codes:
		return {}
	from commera.orders.queries import is_webshop_order

	sales_order = frappe.qb.DocType("Sales Order")
	sales_order_item = frappe.qb.DocType("Sales Order Item")
	query = (
		frappe.qb.from_(sales_order_item)
		.join(sales_order)
		.on(sales_order.name == sales_order_item.parent)
		.select(
			sales_order_item.item_code,
			Sum(sales_order_item.qty),
			Sum(sales_order_item.base_amount),
			Max(sales_order.transaction_date),
		)
		.where(is_webshop_order(sales_order))
		.where(sales_order_item.item_code.isin(item_codes))
		.where(Coalesce(sales_order_item.commera_is_gift_card, 0) == 0)
		.groupby(sales_order_item.item_code)
	)
	if from_date:
		query = query.where(sales_order.transaction_date >= from_date)
	if to_date:
		query = query.where(sales_order.transaction_date <= to_date)
	rows = query.run()
	return {row[0]: {"units": cint(row[1]), "revenue": flt(row[2]), "last_sold": row[3]} for row in rows}


def get_item_sales_window_and_lifetime(window_start, to_date, item_codes):
	"""30-day units and lifetime last_sold per item_code in one SQL pass without a giant IN (...) list."""
	if not item_codes:
		return {}, {}
	from commera.orders.queries import is_webshop_order

	wanted = set(item_codes)
	sales_order = frappe.qb.DocType("Sales Order")
	sales_order_item = frappe.qb.DocType("Sales Order Item")
	query = (
		frappe.qb.from_(sales_order)
		.join(sales_order_item)
		.on(sales_order_item.parent == sales_order.name)
		.select(
			sales_order_item.item_code,
			Sum(
				frappe.qb.terms.Case()
				.when(sales_order.transaction_date >= window_start, sales_order_item.qty)
				.else_(0)
			),
			Max(sales_order.transaction_date),
		)
		.where(is_webshop_order(sales_order))
		.where(sales_order.transaction_date <= to_date)
		.where(Coalesce(sales_order_item.commera_is_gift_card, 0) == 0)
		.groupby(sales_order_item.item_code)
	)
	if len(wanted) <= 50:
		query = query.where(sales_order_item.item_code.isin(list(wanted)))
	rows = query.run()
	sales_30d, sales_lifetime = {}, {}
	for item_code, units_30d, last_sold in rows:
		if item_code not in wanted:
			continue
		if cint(units_30d):
			sales_30d[item_code] = {"units": cint(units_30d)}
		sales_lifetime[item_code] = {"last_sold": last_sold}
	return sales_30d, sales_lifetime


def read_inventory_report_rows() -> list[tuple]:
	"""Slim tuple query for get_inventory_report: avoids building thousands of full UI dicts or sorting."""
	warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
	csi = frappe.qb.DocType("Color Size Item")
	sav = frappe.qb.DocType("Style Attribute Variant")
	tpl = frappe.qb.DocType("Item").as_("tpl_item")
	var_item = frappe.qb.DocType("Item").as_("var_item")
	bin_dt = frappe.qb.DocType("Bin")
	product_expr = Coalesce(NullIf(tpl.item_name, ""), sav.item_style)
	option_expr = Coalesce(NullIf(sav.attribute_value, ""), sav.display_name)
	stock_expr = Coalesce(bin_dt.actual_qty, 0) if warehouse else frappe.qb.terms.ValueWrapper(0)
	query = (
		frappe.qb.from_(csi)
		.join(sav)
		.on(sav.name == csi.parent)
		.left_join(tpl)
		.on(tpl.name == sav.item_style)
		.left_join(var_item)
		.on(var_item.name == csi.item_code)
		.where(
			(csi.parenttype == "Style Attribute Variant")
			& (Coalesce(csi.item_code, "") != "")
			& (Coalesce(tpl.is_stock_item, 1) == 1)
			& (Coalesce(var_item.is_stock_item, 1) == 1)
		)
	)
	if warehouse:
		query = query.left_join(bin_dt).on(
			(bin_dt.item_code == csi.item_code) & (bin_dt.warehouse == warehouse)
		)
	return query.select(csi.item_code, product_expr, sav.item_style, option_expr, stock_expr).run()


def read_default_rates_map(item_codes: list[str]) -> dict[str, float]:
	"""Default selling price list rates for inventory valuation, using a fast tuple query when prices are direct."""
	if not item_codes:
		return {}
	from commera.catalog.base_prices import can_use_direct_item_price, is_public_price, is_valid_on
	from commera.catalog.pricing import get_selling_price_lists

	if can_use_direct_item_price():
		default_price_list, _sale_price_list = get_selling_price_lists()
		if not default_price_list:
			return {}
		price = frappe.qb.DocType("Item Price")
		rows = (
			frappe.qb.from_(price)
			.select(price.item_code, price.price_list_rate)
			.where(
				(price.price_list == default_price_list)
				& (price.selling == 1)
				& is_public_price(price)
				& is_valid_on(price, frappe.utils.nowdate())
			)
			.run()
		)
		return {code: float(rate or 0) for code, rate in rows}
	return get_default_rates(item_codes)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_inventory_report(months: int = REPORT_MONTHS_DEFAULT, days: int = 0):
	"""Stock value and sell-through for the shop's own ecommerce warehouse. "Value" prices on-hand stock at
	today's selling price - "what my shelves are worth to sell", not ERPNext's landed-cost valuation."""
	frappe.only_for(("System Manager", COMMERA_ADMIN))

	start, today, days = report_window(months, days)

	raw_rows = read_inventory_report_rows()
	item_codes = [row[0] for row in raw_rows]
	rates = read_default_rates_map(item_codes)

	stock_value_now = 0.0
	units_on_hand_now = 0.0
	for item_code, _product, _product_name, _option, stock in raw_rows:
		qty = float(stock or 0)
		units_on_hand_now += qty
		if qty:
			stock_value_now += qty * rates.get(item_code, 0.0)
	avg_price = stock_value_now / units_on_hand_now if units_on_hand_now else 0.0

	window_start_30d = add_days(today, -29)
	sales_30d, sales_lifetime = get_item_sales_window_and_lifetime(window_start_30d, today, item_codes)
	units_sold_30d = sum(row["units"] for row in sales_30d.values())

	stock_by_template, units_30d_by_template, titles_by_template = {}, {}, {}
	dead_stock = []
	for item_code, product, template, option, stock in raw_rows:
		qty = float(stock or 0)
		sold_30 = sales_30d.get(item_code, {}).get("units", 0)
		if template:
			stock_by_template[template] = stock_by_template.get(template, 0.0) + qty
			units_30d_by_template[template] = units_30d_by_template.get(template, 0) + sold_30
			if template not in titles_by_template:
				titles_by_template[template] = product or template
		if qty > 0 and not sold_30:
			last_sold = sales_lifetime.get(item_code, {}).get("last_sold")
			dead_stock.append(
				{
					"product": product or template,
					"variant": option,
					"sku": item_code,
					"stock": qty,
					"last_sold_days": date_diff(today, last_sold) if last_sold else None,
					"value": qty * rates.get(item_code, 0.0),
				}
			)

	velocity = []
	for template, stock in stock_by_template.items():
		sold = units_30d_by_template.get(template, 0)
		velocity.append(
			{
				"product": titles_by_template.get(template, template),
				"rate": get_rate(sold, sold + stock),
				# Undefined, not zero, when nothing has sold in the window - a bar chart with no
				# real cover figure should read as a gap, not "covered forever".
				"days": round(stock / (sold / 30), 1) if sold else None,
			}
		)
	velocity.sort(key=lambda row: row["rate"], reverse=True)
	velocity = velocity[:INVENTORY_VELOCITY_LIMIT]

	# Dead stock: on the shelf with nothing sold in the last 30 days - the section's own subtitle
	# says exactly that, so that is the window this list is scoped to.
	dead_stock.sort(key=lambda row: row["value"], reverse=True)
	dead_stock = dead_stock[:DEAD_STOCK_LIMIT]
	dead_stock_value = sum(row["value"] for row in dead_stock)

	# Stock value over time: the warehouse's day-by-day on-hand qty from analytics_dashboard's ledger
	# walk-back, priced at today's blended average - this data model carries no historical valuation.
	movement = get_stock_movement(str(start), str(today))
	value_by_month = {}
	for label, on_hand in zip(movement["labels"], movement["on_hand"], strict=True):
		# Walking the ledger back through this shop's single seeded Stock Reconciliation can drift below
		# zero for the months before it - clamp rather than show a shelf holding negative units.
		value_by_month[period_key(label, days)] = max(flt(on_hand), 0.0) * avg_price
	stock_value_by_month = [
		{"month": key, "label": period_label(key, days), "value": round(value_by_month.get(key, 0), 2)}
		for key in sorted(report_buckets(start, today, days))
	]

	return {
		"currency": get_store_currency(),
		"stats": {
			"stock_value": {"value": round(stock_value_now, 2)},
			"units_on_hand": {"value": units_on_hand_now},
			"days_of_cover": {
				"value": round(units_on_hand_now / (units_sold_30d / 30), 1) if units_sold_30d else None
			},
			"dead_stock_value": {"value": round(dead_stock_value, 2)},
		},
		"period": report_dates(start, today),
		"stock_value_by_month": stock_value_by_month,
		"velocity": velocity,
		"dead_stock": dead_stock,
	}


def get_sessions_by_month(start, today):
	days = 0
	"""Distinct sessions per month, bucketed in SQL - one GROUP BY over 34k+ events, never a Python loop.
	DATE_FORMAT token syntax differs between MariaDB and Postgres, so the format is picked per backend."""
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	date_format = "%Y-%m" if frappe.db.db_type != "postgres" else "YYYY-MM"
	month_bucket = DateFormat(analytics_event.creation, date_format)
	rows = (
		frappe.qb.from_(analytics_event)
		.select(month_bucket.as_("month"), Count(analytics_event.session_id).distinct())
		.where(analytics_event.creation >= start)
		.where(analytics_event.creation < add_days(today, 1))
		.groupby(month_bucket)
		.run()
	)
	sessions_by_key = {row[0]: cint(row[1]) for row in rows}
	return [
		{"month": key, "label": period_label(key, days), "sessions": sessions_by_key.get(key, 0)}
		for key in sorted(report_buckets(start, today, days))
	]


def get_channel_split(from_date, to_date):
	"""Session count by first-touch channel only - a donut needs a handful of slices, not
	analytics_dashboard.get_traffic_sources' full source x medium x campaign grouping."""
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	start, end = get_window(from_date, to_date)
	source = Coalesce(NullIf(analytics_event.utm_source, ""), "Direct")
	sessions = Count(analytics_event.session_id).distinct()
	rows = (
		frappe.qb.from_(analytics_event)
		.select(source, sessions)
		.where(in_window(analytics_event.creation, start, end))
		.groupby(source)
		.orderby(sessions, order=Order.desc)
		.run()
	)
	return [{"source": row[0], "sessions": cint(row[1])} for row in rows]


def read_funnel_pair(from_date, to_date, previous_from, previous_to):
	"""Current and previous window funnel stage counts in two queries instead of eight."""
	cur_start, cur_end = get_window(from_date, to_date)
	prev_start, _prev_end = get_window(previous_from, previous_to)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	period = frappe.qb.terms.Case().when(analytics_event.creation >= cur_start, "current").else_("previous")

	total_rows = (
		frappe.qb.from_(analytics_event)
		.select(period.as_("period"), Count(analytics_event.session_id).distinct())
		.where((analytics_event.creation >= prev_start) & (analytics_event.creation < cur_end))
		.groupby(period)
		.run()
	)
	stage_rows = (
		frappe.qb.from_(analytics_event)
		.select(period.as_("period"), analytics_event.event, Count(analytics_event.session_id).distinct())
		.where((analytics_event.creation >= prev_start) & (analytics_event.creation < cur_end))
		.groupby(period, analytics_event.event)
		.run()
	)
	totals = {row[0]: cint(row[1]) for row in total_rows}
	stages_map = {(row[0], row[1]): cint(row[2]) for row in stage_rows}

	def build_stages(p_key):
		stages = [{"key": "sessions", "label": "Sessions", "count": totals.get(p_key, 0)}]
		for key, label, event in FUNNEL_STAGES:
			stages.append({"key": key, "label": label, "count": stages_map.get((p_key, event), 0)})
		return stages

	return build_stages("current"), build_stages("previous")


def read_storefront_metrics_single_pass(
	start, today, from_date, to_date, previous_from, previous_to, days=0, top_pages_limit=TOP_PAGES_LIMIT
):
	"""Compute funnels, monthly sessions, channels, and landing pages in one covering-index scan."""
	from collections import defaultdict

	from frappe.query_builder.functions import Cast_

	cur_start, cur_end = get_window(from_date, to_date)
	prev_start, _prev_end = get_window(previous_from, previous_to)
	analytics_event = frappe.qb.DocType("Storefront Analytics Event")
	is_cur_expr = frappe.qb.terms.Case().when(analytics_event.creation >= cur_start, 1).else_(0)
	char_type = "TEXT" if frappe.db.db_type == "postgres" else "CHAR"
	ts_expr = Cast_(analytics_event.creation, char_type)

	rows = (
		frappe.qb.from_(analytics_event)
		.select(
			is_cur_expr,
			ts_expr,
			analytics_event.event,
			analytics_event.utm_source,
			analytics_event.session_id,
			analytics_event.path,
		)
		.where((analytics_event.creation >= prev_start) & (analytics_event.creation < cur_end))
		.where(analytics_event.session_id.isnotnull())
		.orderby(analytics_event.creation, order=Order.asc)
		.run()
	)

	cur_sessions_set = set()
	prev_sessions_set = set()
	cur_event_sessions: dict[str, set] = defaultdict(set)
	prev_event_sessions: dict[str, set] = defaultdict(set)
	month_sessions: dict[str, set] = defaultdict(set)
	channel_sessions: dict[str, set] = defaultdict(set)
	first_pv_ts: dict[str, str] = {}
	landing_paths: dict[str, set[str]] = {}
	bucket_len = 10 if days else 7

	for is_cur, ts_str, event, utm_source, session_id, path in rows:
		if is_cur:
			cur_sessions_set.add(session_id)
			cur_event_sessions[event].add(session_id)
			month_sessions[ts_str[:bucket_len]].add(session_id)
			channel_sessions[utm_source or "Direct"].add(session_id)
			if event == "page_view":
				first_ts = first_pv_ts.get(session_id)
				if first_ts is None:
					first_pv_ts[session_id] = ts_str
					landing_paths[session_id] = {"/" if path is None else path}
				elif ts_str == first_ts:
					landing_paths[session_id].add("/" if path is None else path)
		else:
			prev_sessions_set.add(session_id)
			prev_event_sessions[event].add(session_id)

	def build_stages(total_set, event_map):
		stages = [{"key": "sessions", "label": "Sessions", "count": len(total_set)}]
		for key, label, event in FUNNEL_STAGES:
			stages.append({"key": key, "label": label, "count": len(event_map.get(event, ()))})
		return stages

	funnel = build_stages(cur_sessions_set, cur_event_sessions)
	previous_funnel = build_stages(prev_sessions_set, prev_event_sessions)
	sessions_by_month = [
		{"month": key, "label": period_label(key, days), "sessions": len(month_sessions.get(key, ()))}
		for key in sorted(report_buckets(start, today, days))
	]
	channels = sorted(
		[{"channel": src, "sessions": len(sids)} for src, sids in channel_sessions.items()],
		key=lambda row: row["sessions"],
		reverse=True,
	)

	purchased = cur_event_sessions.get("purchase", set())
	path_sessions: dict[str, int] = defaultdict(int)
	path_purchases: dict[str, int] = defaultdict(int)
	for sid, paths in landing_paths.items():
		is_buyer = sid in purchased
		for p in paths:
			path_sessions[p] += 1
			if is_buyer:
				path_purchases[p] += 1
	top_pages = [
		{"page": p, "views": count, "conversion": get_rate(path_purchases.get(p, 0), count)}
		for p, count in sorted(path_sessions.items(), key=lambda kv: kv[1], reverse=True)[:top_pages_limit]
	]
	return funnel, previous_funnel, sessions_by_month, channels, top_pages


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_storefront_report(months: int = REPORT_MONTHS_DEFAULT, days: int = 0):
	"""Sessions/funnel/traffic/top pages for the trailing N months in a single covering-index pass."""
	frappe.only_for(("System Manager", COMMERA_ADMIN))

	start, today, days = report_window(months, days)
	from_date, to_date = str(start), str(today)
	previous_from, previous_to = (str(value) for value in get_previous_window(from_date, to_date))

	funnel, previous_funnel, sessions_by_month, channels, top_pages = read_storefront_metrics_single_pass(
		start, today, from_date, to_date, previous_from, previous_to, days
	)

	def stage_count(stages, key):
		return next((row["count"] for row in stages if row["key"] == key), 0)

	cur_sessions = stage_count(funnel, "sessions")
	prev_sessions = stage_count(previous_funnel, "sessions")
	cur_conversion = get_rate(stage_count(funnel, "purchased"), cur_sessions)
	prev_conversion = get_rate(stage_count(previous_funnel, "purchased"), prev_sessions)

	add_to_cart_rate = get_rate(stage_count(funnel, "added_to_cart"), cur_sessions)
	checkout_completion_rate = get_rate(
		stage_count(funnel, "purchased"), stage_count(funnel, "reached_checkout")
	)
	previous_add_to_cart_rate = get_rate(stage_count(previous_funnel, "added_to_cart"), prev_sessions)
	previous_checkout_completion_rate = get_rate(
		stage_count(previous_funnel, "purchased"), stage_count(previous_funnel, "reached_checkout")
	)

	return {
		"stats": {
			"sessions": {"value": cur_sessions, "previous": prev_sessions},
			"conversion_rate": {"value": cur_conversion, "previous": prev_conversion},
			"add_to_cart_rate": {"value": add_to_cart_rate, "previous": previous_add_to_cart_rate},
			"checkout_completion_rate": {
				"value": checkout_completion_rate,
				"previous": previous_checkout_completion_rate,
			},
		},
		"period": report_dates(start, today),
		"sessions_by_month": sessions_by_month,
		"channels": channels,
		"funnel": [{"stage": row["label"], "count": row["count"]} for row in funnel],
		"top_pages": top_pages,
	}
