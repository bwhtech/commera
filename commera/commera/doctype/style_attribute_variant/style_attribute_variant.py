# Copyright (c) 2025, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import append_number_if_name_exists
from frappe.utils.data import cstr, flt
from frappe.website.utils import cleanup_page_name

from commera.catalog.option_rules import MAX_PRODUCT_OPTIONS
from commera.catalog.pricing import (
	get_base_price_rows_by_key,
	get_selling_price_lists,
	upsert_item_prices,
)
from commera.catalog.stock import stock_receipt_payload
from commera.gift_cards.products import check_price_is_editable
from commera.platform.request_keys import run_once_per_request_key


class StyleAttributeVariant(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF
		from frappe.website.doctype.website_slideshow_item.website_slideshow_item import (
			WebsiteSlideshowItem,
		)

		from commera.commera.doctype.color_size_item.color_size_item import (
			ColorSizeItem,
		)
		from commera.commera.doctype.variant_option_value.variant_option_value import (
			VariantOptionValue,
		)

		attribute_name: DF.Data | None
		attribute_value: DF.Data
		average_rating: DF.Float
		configurator: DF.Link
		display_name: DF.Data
		images: DF.Table[WebsiteSlideshowItem]
		is_published: DF.Check
		item_group: DF.Link | None
		item_style: DF.Link
		json_ld: DF.Code | None
		meta_description: DF.SmallText | None
		meta_keywords: DF.Data | None
		meta_title: DF.Data | None
		noindex: DF.Check
		og_image: DF.AttachImage | None
		option_values: DF.Table[VariantOptionValue]
		review_count: DF.Int
		route: DF.Data | None
		sizes: DF.Table[ColorSizeItem]

	# end: auto-generated types
	def autoname(self):
		name = f"{self.item_style} - {self.attribute_value}"
		safe_name = name.replace("<", "").replace(">", "")
		self.name = name if safe_name == name else append_number_if_name_exists(self.doctype, safe_name)

	def validate(self):
		self.validate_option_count()
		self.unpublish_if_incomplete_data()

	def validate_option_count(self):
		if any(row.position > MAX_PRODUCT_OPTIONS for row in self.option_values):
			frappe.throw(_("A product can have at most {0} options").format(MAX_PRODUCT_OPTIONS))

	@staticmethod
	def get_translation_sources(field: str, names: list[str]) -> dict[str, str | None]:
		"""Translation sources of fields without a column, by product name, in one query.
		The product page shows its Item's description, so that is what a translation translates."""
		if field != "description":
			return {}
		product, item = frappe.qb.DocType("Style Attribute Variant"), frappe.qb.DocType("Item")
		return dict(
			frappe.qb.from_(product)
			.join(item)
			.on(item.name == product.item_style)
			.select(product.name, item.description)
			.where(product.name.isin(names))
			.run()
		)

	def before_save(self):
		if not self.route:
			self.route = self.scrub(self.name)
		if self.is_new() or self.has_value_changed("route"):
			self.route = self.get_unique_route(self.route)
		self.update_item_group()

	def get_unique_route(self, route: str) -> str:
		"""`route`, or `route-2`, `route-3`, ... when another product already serves it."""
		candidate, suffix = route, 1
		while frappe.db.exists(self.doctype, {"route": candidate, "name": ["!=", self.name]}):
			suffix += 1
			candidate = f"{route}-{suffix}"
		return candidate

	def scrub(self, text):
		return cleanup_page_name(text).replace("_", "-")

	def update_item_group(self):
		if not self.item_group:
			self.item_group = frappe.db.get_value("Item", self.item_style, "item_group", cache=True)
			item_group_mapping = frappe.get_cached_doc("Commera Settings").ecommerce_item_group_mapping
			for mapping in item_group_mapping:
				if mapping.original_item_group == self.item_group:
					self.item_group = mapping.ecommerce_item_group
					break

	@frappe.whitelist(methods=["POST"])
	def add_images(self, file_urls: list[str] | str):
		self.check_permission("write")
		if isinstance(file_urls, str):
			file_urls = frappe.parse_json(file_urls)

		existing = {row.image for row in self.images}
		for file_url in file_urls:
			if not can_read_file_url(file_url):
				frappe.throw(_("This image is not available. Upload it again: {0}").format(file_url))
			if file_url not in existing:
				existing.add(file_url)
				self.append("images", {"image": file_url})

		self.save()

	@frappe.whitelist(methods=["POST"])
	def remove_image(self, file_url: str):
		self.check_permission("write")
		matching_rows = [row for row in self.images if row.image == file_url]
		if not matching_rows:
			frappe.throw(_("Image not found on this variant: {0}").format(file_url))

		for row in matching_rows:
			self.remove(row)

		self.save()

	@frappe.whitelist(methods=["POST"])
	def clear_images(self):
		self.check_permission("write")
		if not self.images:
			return
		self.set("images", [])
		self.save()

	@frappe.whitelist()
	def get_size_prices(self):
		frappe.has_permission("Item Price", ptype="read", throw=True)
		default_price_list, sale_price_list = get_selling_price_lists()
		item_codes = [row.item_code for row in self.sizes if row.item_code]
		price_row_by_key = get_base_price_rows_by_key(item_codes, [default_price_list, sale_price_list])

		def get_rate(item_code, price_list):
			price_row = price_row_by_key.get((cstr(item_code), price_list))
			return price_row.price_list_rate if price_row else None

		return {
			"default_price_list": default_price_list,
			"sale_price_list": sale_price_list,
			"sizes": [
				{
					"size": row.size,
					"item_code": row.item_code,
					"default_rate": get_rate(row.item_code, default_price_list),
					"sale_rate": get_rate(row.item_code, sale_price_list),
				}
				for row in self.sizes
				if row.item_code
			],
		}

	@frappe.whitelist(methods=["POST"])
	def save_size_prices(self, size_prices: list | str):
		self.check_permission("write")
		frappe.has_permission("Item Price", ptype="write", throw=True)
		frappe.has_permission("Item Price", ptype="create", throw=True)
		check_price_is_editable(self.item_style)
		size_prices = frappe.parse_json(size_prices)
		default_price_list, sale_price_list = get_selling_price_lists()

		valid_item_codes = {cstr(row.item_code) for row in self.sizes if row.item_code}
		rate_by_key = {}
		for entry in size_prices:
			item_code = cstr(entry.get("item_code"))
			if item_code not in valid_item_codes:
				frappe.throw(_("Item {0} is not a size of this variant").format(item_code))
			for price_list, rate in (
				(default_price_list, entry.get("default_rate")),
				(sale_price_list, entry.get("sale_rate")),
			):
				if flt(rate) > 0:
					rate_by_key[(item_code, price_list)] = flt(rate)

		if not rate_by_key:
			return {"created": 0, "updated": 0}

		counts = upsert_item_prices(rate_by_key, item_template=self.item_style, overwrite_existing=True)
		return {"created": counts["created"], "updated": counts["updated"]}

	@frappe.whitelist(methods=["POST"])
	def receive_stock(
		self,
		received_quantities: dict | str,
		valuation_rates: dict | str | None = None,
		request_key: str | None = None,
	):
		self.check_permission("write")
		check_stock_receipt_permission()
		return run_once_per_request_key(
			"desk.receive_stock",
			request_key,
			[self.name, *stock_receipt_payload(received_quantities, valuation_rates)],
			lambda: self.book_stock_receipt(received_quantities, valuation_rates),
		)

	def book_stock_receipt(self, received_quantities: dict | str, valuation_rates: dict | str | None) -> str:
		self.check_permission("write")
		check_stock_receipt_permission()

		received_quantities = frappe.parse_json(received_quantities)
		if not isinstance(received_quantities, dict):
			frappe.throw(_("received_quantities must map item codes to quantities"))

		valuation_rates = frappe.parse_json(valuation_rates) if valuation_rates else {}
		if not isinstance(valuation_rates, dict):
			frappe.throw(_("valuation_rates must map item codes to rates"))

		variant_item_codes = {cstr(row.item_code) for row in self.sizes if row.item_code}
		foreign_item_codes = sorted((set(received_quantities) | set(valuation_rates)) - variant_item_codes)
		if foreign_item_codes:
			frappe.throw(_("Item {0} is not a size of this variant").format(", ".join(foreign_item_codes)))

		receipt_quantities = {}
		for item_code, quantity in received_quantities.items():
			quantity = flt(quantity)
			if quantity < 0:
				frappe.throw(_("Receive Qty cannot be negative for {0}").format(item_code))
			if quantity:
				receipt_quantities[item_code] = quantity

		if not receipt_quantities:
			frappe.throw(_("Enter a Receive Qty for at least one size"))

		ensure_stock_items(receipt_quantities)

		warehouse = frappe.get_cached_value("Commera Settings", "Commera Settings", "ecommerce_warehouse")
		if not warehouse:
			frappe.throw(_("Set Ecommerce Warehouse in Commera Settings before receiving stock"))

		stock_entry = frappe.new_doc("Stock Entry")
		stock_entry.stock_entry_type = "Material Receipt"
		stock_entry.company = frappe.get_cached_value("Warehouse", warehouse, "company")
		for item_code, quantity in receipt_quantities.items():
			row = {"item_code": item_code, "qty": quantity, "t_warehouse": warehouse}
			valuation_rate = flt(valuation_rates.get(item_code))
			if valuation_rate < 0:
				frappe.throw(_("Valuation Rate cannot be negative for {0}").format(item_code))
			if valuation_rate:
				row["basic_rate"] = valuation_rate
				row["set_basic_rate_manually"] = 1
			stock_entry.append("items", row)
		stock_entry.insert()

		for row in stock_entry.items:
			if not row.basic_rate:
				row.allow_zero_valuation_rate = 1
		stock_entry.submit()
		return stock_entry.name

	def unpublish_if_incomplete_data(self):
		if not self.is_published:
			return
		if not self.sizes:
			self.is_published = False
			frappe.msgprint(frappe._("Cannot publish without Sizes"))


def check_stock_receipt_permission() -> None:
	for permission_type in ("create", "submit"):
		frappe.has_permission("Stock Entry", ptype=permission_type, throw=True)


def ensure_stock_items(item_codes) -> None:
	"""Refuse stock edits on non-stock items like digital gift cards before ERPNext rejects the entry."""
	codes = sorted({cstr(code) for code in item_codes if cstr(code)})
	if not codes:
		return
	non_stock = sorted(
		frappe.get_all("Item", filters={"name": ["in", codes], "is_stock_item": 0}, pluck="name")
	)
	if non_stock:
		frappe.throw(_("Stock is not tracked for {0}.").format(", ".join(non_stock)))


def can_read_file_url(file_url: str) -> bool:
	"""A File the user may not read counts as missing, so the error tells nothing about it."""
	file_names = frappe.get_all("File", filters={"file_url": file_url}, pluck="name")
	return any(frappe.has_permission("File", "read", doc=name) for name in file_names)
