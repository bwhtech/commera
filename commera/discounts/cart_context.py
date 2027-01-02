from dataclasses import dataclass, field
from functools import cached_property

import frappe
from erpnext.setup.utils import get_exchange_rate
from frappe.utils.data import cint, cstr, flt

from commera.checkout.cod import is_cod
from commera.checkout.prices import get_document_prices
from commera.localization.address_states import normalize_phone


@dataclass
class CartContext:
	doc: object
	payment_kind: str
	customer: str | None
	customer_group: str | None
	email: str | None
	sale_by_item_code: dict = field(default_factory=dict)
	exchange_rates: dict = field(default_factory=dict)
	offered_option: dict | None = None
	gift_card_items: set[str] | None = None
	allow_targeted_gift_card_discounts: bool | None = None

	@property
	def items(self) -> list:
		return self.doc.items

	@cached_property
	def phone(self) -> str | None:
		# Storefront carts keep the phone the shopper typed on the address, not on the contact fields.
		phone = self.doc.get("contact_mobile") or self.doc.get("contact_phone")
		for fieldname in ("customer_address", "shipping_address_name"):
			if phone:
				break
			if address := self.doc.get(fieldname):
				phone = frappe.db.get_value("Address", address, "phone")
		return (normalize_phone(phone) or "").replace(" ", "").replace("-", "") or None

	@cached_property
	def quotation_name(self) -> str | None:
		"""The checkout this document belongs to. A cart preview carries its open quotation on a flag."""
		if self.doc.doctype == "Sales Order":
			return next((item.prevdoc_docname for item in self.items if item.get("prevdoc_docname")), None)
		if name := self.doc.flags.get("_commera_open_quotation"):
			return name
		return None if self.doc.is_new() else self.doc.name

	@property
	def currency(self) -> str:
		return self.doc.currency

	@property
	def subtotal(self) -> float:
		return sum(flt(item.amount) for item in self.items)

	@property
	def quantity(self) -> int:
		return sum(cint(item.qty) for item in self.items)

	def is_gift_card(self, item) -> bool:
		if cint(item.get("commera_is_gift_card")):
			return True
		if self.gift_card_items is None:
			from commera.gift_cards.checkout import get_gift_card_item_codes

			self.gift_card_items = get_gift_card_item_codes([row.item_code for row in self.items])
		return cstr(item.item_code) in self.gift_card_items

	def allows_targeted_gift_card_discounts(self) -> bool:
		if self.allow_targeted_gift_card_discounts is None:
			value = frappe.get_cached_value(
				"Commera Gift Card Settings",
				"Commera Gift Card Settings",
				"allow_targeted_discounts_on_gift_cards",
			)
			self.allow_targeted_gift_card_discounts = bool(cint(value))
		return self.allow_targeted_gift_card_discounts

	def is_eligible_for_minimum(self, item, discount=None) -> bool:
		if not self.is_gift_card(item):
			return True
		if not discount or not self.allows_targeted_gift_card_discounts():
			return False
		return any(discount.has_explicit_item_target(item, role) for role in ("Applies To", "Buys", "Gets"))

	def get_eligible_subtotal(self, discount=None) -> float:
		return sum(flt(item.amount) for item in self.items if self.is_eligible_for_minimum(item, discount))

	def get_eligible_quantity(self, discount=None) -> int:
		return sum(cint(item.qty) for item in self.items if self.is_eligible_for_minimum(item, discount))

	@property
	def delivery_option(self) -> dict | None:
		# Priced before any shipping discount.
		if self.offered_option:
			return self.offered_option
		if not self.doc.get("custom_delivery_option"):
			return None
		return {
			"title": self.doc.custom_delivery_option,
			"amount": flt(self.doc.get("custom_delivery_charge"))
			+ flt(self.doc.get("custom_shipping_discount")),
		}

	def get_exchange_rate(self, currency: str | None) -> float:
		currency = currency or frappe.get_cached_value("Company", self.doc.company, "default_currency")
		if currency == self.currency:
			return 1.0
		if currency not in self.exchange_rates:
			self.exchange_rates[currency] = flt(
				get_exchange_rate(currency, self.currency, self.doc.get("transaction_date"), "for_selling")
			)
		return self.exchange_rates[currency]

	def convert(self, amount: float, currency: str | None) -> float:
		return flt(amount) * self.get_exchange_rate(currency) if flt(amount) else 0.0

	def is_on_sale(self, item_code: str) -> bool:
		"""On sale in the document's market: a sale rate below the compare-at rate, as its prices show."""
		if item_code not in self.sale_by_item_code:
			item_codes = {item_code, *(item.item_code for item in self.items)}
			self.sale_by_item_code.update(get_sale_states(self.doc, list(item_codes)))
		return self.sale_by_item_code[item_code]


def get_sale_states(doc, item_codes: list[str]) -> dict[str, bool]:
	# A staff-made document has no market: it reads the store's lists, as it always did.
	prices = get_document_prices(doc)
	sale, compare_at = prices.get_base_rates(item_codes)
	return {
		item_code: prices.compare_at(sale.get(item_code), compare_at.get(item_code)) is not None
		for item_code in item_codes
	}


def get_cart_context(doc) -> CartContext:
	customer = doc.get("customer") or (doc.party_name if doc.get("quotation_to") == "Customer" else None)
	return CartContext(
		doc=doc,
		payment_kind=get_payment_kind(doc),
		customer=customer,
		customer_group=frappe.get_cached_value("Customer", customer, "customer_group") if customer else None,
		email=cstr(doc.get("contact_email")).strip().lower() or None,
	)


def get_payment_kind(doc) -> str:
	"""A cart is priced as prepaid until checkout says otherwise; an order knows how it is paid."""
	if doc.flags.commera_payment_kind:
		return doc.flags.commera_payment_kind
	return "cod" if is_cod(doc.get("custom_ecommerce_payment_mode")) else "prepaid"
