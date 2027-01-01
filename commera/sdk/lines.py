"""Cart, checkout and order lines in the request language: the title of the product that sells each item."""

from functools import cached_property

import frappe
from frappe import _

from commera.catalog.option_rules import (
	DEFAULT_OPTION_VALUE,
	DEFAULT_SIZE_VALUE,
	get_variant_title,
	names_option,
)
from commera.gift_cards.checkout import get_gift_card_item_codes
from commera.localization import get_localization
from commera.sdk.catalog import get_option_color, translate_products, translate_term
from commera.sdk.types import CartLineProduct
from commera.search.record_builder import images_for_variants


def get_cart_options(product: frappe._dict) -> str:
	option = get_option_color(product.attribute_value)
	if option and names_option(product.title, option):
		option = None
	return " · ".join(part for part in (option, translate_term(product.size)) if part)


class LineProducts:
	"""The products that sell a set of items, read once with one translate() call for all lines.
	Item codes and sizes stay in source form; only titles are translated."""

	def __init__(self, item_codes: list[str], *, size_rows: list | None = None):
		self.item_codes = list({code for code in item_codes if code})
		self._size_rows = size_rows
		self.localization = get_localization()

	def get_title(self, item_code: str, item_name: str | None) -> str | None:
		"""The line title as on the product card, followed by the size, like the Item's own name."""
		if self.localization.language.code == self.localization.default_language.code:
			return item_name
		product = self.products.get(item_code)
		if not product or not product.title:
			return _(item_name, lang=self.localization.language.code) if item_name else item_name
		return get_product_label(product)

	def get_order_title(
		self, item_code: str, item_name: str | None, *, with_options: bool = True
	) -> str | None:
		"""As get_title, but an imported ERPNext variant keeps ERPNext's "<title>-<abbreviations>" name, so an
		order line is titled from its product in every language."""
		if not with_options and (product := self.products.get(item_code)) and product.title:
			return product.title
		if self.localization.language.code != self.localization.default_language.code:
			return self.get_title(item_code, item_name)
		product = self.products.get(item_code)
		if not product or not product.title:
			return item_name
		option = product.attribute_value or DEFAULT_OPTION_VALUE
		options = [] if names_option(product.title, option) else [option]
		return get_variant_title(product.title, [*options, product.size or DEFAULT_SIZE_VALUE])

	def get_label(self, item_code: str) -> str:
		"""The product and size for a message to the shopper, in any language; never the item code."""
		product = self.products.get(item_code)
		if product and product.title:
			return get_product_label(product)
		return frappe.get_cached_value("Item", item_code, "item_name") or item_code

	def get_cart_products(self) -> dict[str, CartLineProduct]:
		"""The published product, size and image that sell each item."""
		if not self.item_codes:
			return {}
		from commera.storefront.cache import get_or_compute

		def _build():
			published = {code: product for code, product in self.products.items() if product.is_published}
			images = images_for_variants(list({product.name for product in published.values()}))
			gift_card_codes = get_gift_card_item_codes(set(published))
			return {
				code: {
					"handle": product.route,
					"title": product.title,
					"variant_title": get_cart_options(product),
					"image": images.get(product.name, {}).get("image"),
					"is_gift_card": code in gift_card_codes,
				}
				for code, product in published.items()
			}

		return get_or_compute(
			"line_products.cart",
			tuple(sorted(self.item_codes)),
			("catalog", "shop"),
			_build,
			ttl=120,
		)

	@cached_property
	def products(self) -> dict[str, frappe._dict]:
		"""{item_code: product}, unpublished products included so old orders keep their titles."""
		if not self.item_codes:
			return {}
		if self._size_rows is None:
			from commera.storefront.cache import get_or_compute

			def _load_plain():
				sizes = frappe.get_all(
					"Color Size Item",
					filters={"item_code": ("in", self.item_codes), "parenttype": "Style Attribute Variant"},
					fields=["item_code", "size", "parent"],
				)
				variants = read_variants([row.parent for row in sizes])
				return {
					row.item_code: dict(variants[row.parent], size=row.size)
					for row in sizes
					if row.parent in variants
				}

			cached = get_or_compute(
				"line_products.items",
				tuple(sorted(self.item_codes)),
				("catalog", "shop"),
				_load_plain,
				ttl=120,
			)
			return {code: frappe._dict(val) for code, val in cached.items()}

		sizes = self._size_rows
		variants = read_variants([row.parent for row in sizes])
		return {
			row.item_code: frappe._dict(variants[row.parent], size=row.size)
			for row in sizes
			if row.parent in variants
		}


def read_variants(names: list[str]) -> dict[str, frappe._dict]:
	variants = frappe.get_all(
		"Style Attribute Variant",
		filters={"name": ("in", list(set(names)) or [""])},
		fields=["name", "route", "display_name", "item_style", "is_published", "attribute_value"],
	)
	titles = translate_products(variants)
	return {
		variant.name: frappe._dict(variant, title=title["display_name"])
		for variant, title in zip(variants, titles, strict=True)
	}


def get_product_label(product: frappe._dict) -> str:
	shown_size = [translate_term(product.size)] if product.size != DEFAULT_SIZE_VALUE else []
	return " - ".join([product.title, *shown_size])
