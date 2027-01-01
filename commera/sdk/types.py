from datetime import date, datetime
from typing import Any, NotRequired, TypedDict

__all__ = [
	"Address",
	"AddressFormat",
	"AppliedCodeCart",
	"AppliedGiftCard",
	"Cart",
	"CartLine",
	"CartLineProduct",
	"CatalogItem",
	"Charge",
	"ChargeSummary",
	"CheckoutItem",
	"CheckoutResult",
	"CheckoutState",
	"CheckoutSummary",
	"Collection",
	"ContentPage",
	"ContentPageLink",
	"Country",
	"CustomerAddress",
	"CustomerProfile",
	"Discount",
	"DiscountAllocation",
	"DiscountInput",
	"DroppedGiftCard",
	"FacetValue",
	"FooterSection",
	"GiftCardBalance",
	"GiftCardCustomerView",
	"GiftCardProductView",
	"GiftCardRecipientView",
	"GiftCardView",
	"Language",
	"Localization",
	"MarketCountries",
	"Menu",
	"MenuItem",
	"NewCartLine",
	"Order",
	"OrderLine",
	"OrderTracking",
	"PaymentMethod",
	"PaymentSession",
	"PickupLocation",
	"PlacedOrder",
	"PriceFacet",
	"PricedCart",
	"PricedCartLine",
	"Product",
	"ProductCard",
	"ProductFacets",
	"ProductOption",
	"ProductOptionValue",
	"ProductPage",
	"ProductVariant",
	"Rating",
	"ReturnOptions",
	"ReturnReason",
	"SearchResults",
	"SelectedOption",
	"ShippingOption",
	"ShippingOptions",
	"Shop",
	"ShopperGiftCard",
	"ShopperGiftCardTransaction",
	"ShopperOrder",
	"ShopperOrderDetail",
	"ShopperOrderPage",
	"Sitemap",
	"SitemapEntry",
	"Stage",
	"TrackingEvent",
	"Typeahead",
	"TypeaheadLink",
	"Wishlist",
]


class Charge(TypedDict):
	"""Included taxes set included=True. Other taxes and plugin fees omit it."""

	description: str
	amount: float
	included: NotRequired[bool]


class TaxGroup(TypedDict):
	"""One line a buyer reads, with the tax rows behind it. `total` is the sum of `lines`."""

	label: str
	total: float
	lines: list[dict]


class TaxSummary(TypedDict):
	"""Taxes added on top of prices, and taxes already inside them. A group with no tax is None."""

	added: TaxGroup | None
	included: TaxGroup | None


class Stage(TypedDict):
	key: str
	label: str


class Address(TypedDict):
	name: str
	address_title: str | None
	address_line1: str
	address_line2: str | None
	city: str
	state: str | None
	pincode: str | None
	country: str
	phone: str | None


class OrderLine(TypedDict):
	line_id: str
	item_code: str
	# In the request language; `size` stays the source value.
	title: str
	size: str | None
	qty: float
	delivered_qty: float
	rate: float
	amount: float
	image: str | None
	is_gift_card: bool
	discount: float
	attributes: dict[str, str]


class ShopperOrder(TypedDict):
	"""Money is in `currency`; the `base_` totals are in the company currency."""

	name: str | int
	customer: str
	customer_name: str
	email: str | None
	phone: str | None
	# The order's shipping address, else its billing one; None when it has neither.
	shipping_address: Address | None
	placed_on: date
	order_type: str
	currency: str
	total: float
	net_total: float
	grand_total: float
	rounded_total: float
	rounding_adjustment: float
	base_grand_total: float
	base_rounded_total: float
	payment_mode: str | None
	payment_state: str
	# The gateway's receipt, such as an M-Pesa receipt; None for gateways whose ids stay hidden.
	payment_receipt: str | None
	payment_receipt_label: str | None
	is_paid: bool
	is_cancelled: bool
	is_store_pickup: bool
	# The stored ladder value that order events fire on, e.g. "Shipped".
	status: str | None
	# The dashboard's badge for the order, so a card matches the order screen.
	stage: Stage
	shipping: float
	cod_charge: float
	plugin_fees: list[Charge]
	taxes: list[Charge]
	tax_summary: TaxSummary
	items: list[OrderLine]
	plugin_fields: dict[str, Any]
	discounts: list["DiscountAllocation"]
	gift_card_amount: float
	applied_gift_cards: list["AppliedGiftCard"]
	attributes: dict[str, str]


class PickupStore(TypedDict):
	title: str
	address_line1: str
	address_line2: str
	city: str
	state: str
	pincode: str
	country: str
	phone: str
	lines: list[str]
	hours: str
	directions_url: str | None


class ShopperOrderDetail(ShopperOrder):
	access: str
	pickup_store: PickupStore | None


class Order(ShopperOrder):
	tags: list[str]


class ShopperOrderPage(TypedDict):
	orders: list[ShopperOrder]
	total: int
	page: int
	page_size: int


class CustomerAddress(Address):
	# The person to address: address_title, or the shopper's name when checkout generated the title.
	recipient_name: str | None
	address_type: str
	email_id: str | None
	is_primary_address: bool
	is_shipping_address: bool
	plugin_fields: dict[str, Any]


class CustomerProfile(TypedDict):
	email: str
	first_name: str
	last_name: str | None
	full_name: str
	phone: str | None


class CartLine(TypedDict):
	item_code: str
	title: str
	qty: float
	rate: float
	amount: float
	discount: float
	attributes: dict[str, str]


class Cart(TypedDict):
	name: str
	customer: str | None
	currency: str
	items: list[CartLine]
	discounts: list["DiscountAllocation"]
	attributes: dict[str, str]
	total: float
	grand_total: float
	plugin_fields: dict[str, Any]


class DiscountInput(TypedDict, total=False):
	title: str
	# "Code" or "Automatic".
	method: str
	# "Amount Off Products", "Amount Off Order", "Buy X Get Y" or "Free Shipping".
	discount_type: str
	# "Percentage" or "Fixed Amount".
	value_type: str
	value: float
	maximum_discount: float
	# {"role": "Applies To" | "Excluded" | "Buys" | "Gets", "target_type": "Item" | "Item Group" | "Brand", "target"}
	targets: list[dict]
	tiers: list[dict]
	starts_on: date
	ends_on: date | None


class Discount(DiscountInput, total=False):
	name: str
	# Active, Scheduled, Expired, Used Up or Disabled.
	status: str
	# Product, Order or Shipping.
	discount_class: str
	codes: list[str]
	times_used: int
	discount_given: float
	sales: float


class DiscountAllocation(TypedDict):
	discount: str
	code: str | None
	title: str
	# Product, Order or Shipping.
	discount_class: str
	amount: float
	# The cart line's idx for a product discount.
	line: int | None


class NewCartLine(TypedDict, total=False):
	item_code: str
	qty: int
	attributes: dict[str, str]
	# Whether the line goes to checkout; True when left out.
	selected: bool


class CartLineProduct(TypedDict):
	"""The published product that sells a cart line's item."""

	handle: str
	title: str
	# The colour and size in the request language, e.g. "Black · M".
	variant_title: str
	image: str | None
	is_gift_card: bool


class PricedCartLine(TypedDict):
	line_id: str
	item_code: str
	title: str
	qty: int
	selected: bool
	attributes: dict[str, str]
	price: float
	rate: float
	# Per unit.
	code_discount: float
	# The Commera Discount on this line.
	discount: str | None
	amount: float
	# False when the market prices the item in neither list: priced at 0, and checkout refuses it.
	available: bool
	# None when no published product sells the item any more.
	product: CartLineProduct | None
	quantity_available: float | None


class DiscountRow(TypedDict):
	# The code, or the automatic discount's title; None for a discount ERPNext gave on its own.
	label: str | None
	amount: float


class AppliedGiftCard(TypedDict):
	gift_card: str
	masked_code: str
	last_characters: str
	amount: float
	balance: float
	remaining_balance: float
	currency: str


class DroppedGiftCard(TypedDict):
	gift_card: str
	masked_code: str
	last_characters: str
	reason: str
	removed: bool


class PricedCart(TypedDict):
	"""Before shipping and exclusive tax; inclusive tax stays in the line price."""

	name: str
	version: str
	# Counts every change, lines cleared by a placed order included; set_lines takes it.
	revision: int
	attributes: dict[str, str]
	# The handle of the market the cart is priced in; its currency, never converted.
	market: str | None
	currency: str
	# {"code", "title", "discount_class", "applied", "reason", "removed"}; reason says why an unapplied
	# code gives nothing. removed: dropped by a market switch, and gone from the next read.
	discount_codes: list[dict]
	# Applied gift card allocations (masked metadata only; never plaintext codes).
	applied_gift_cards: list[AppliedGiftCard]
	dropped_gift_cards: NotRequired[list[DroppedGiftCard]]
	# {"title", "amount"} of each automatic discount the cart gets.
	automatic_discounts: list[dict]
	lines: list[PricedCartLine]
	total_quantity: int
	discounts: list[DiscountRow]
	subtotal: float
	order_discount: float
	total: float
	gift_card_total: float
	amount_due: float
	digital_only: bool
	contains_gift_card: bool
	# Present together only when the cart has inclusive tax.
	items_total: NotRequired[float]
	taxes: NotRequired[list[Charge]]
	tax_summary: NotRequired[TaxSummary]
	# {"label", "total"} of the GST added once the buyer gives an address; None when no GST is added.
	estimated_tax: dict | None
	# The store Shipping Rule's free band, judged after every discount; None when it has none.
	free_delivery_above: float | None
	free_delivery_shortfall: float


class AppliedCodeCart(PricedCart):
	# "discount" or "gift_card".
	applied_kind: str


class ChargeSummary(TypedDict):
	subtotal: float
	# Before discount codes; see discounts.
	items_total: float
	discounts: list[DiscountRow]
	shipping_discounts: list[DiscountRow]
	shipping: float
	cod_charge: float
	plugin_fees: list[Charge]
	taxes: list[Charge]
	tax_summary: TaxSummary
	discount_amount: float
	rounding_adjustment: float
	total: float
	applied_gift_cards: list[AppliedGiftCard]
	gift_card_total: float
	amount_due: float
	free_delivery_above: float | None
	free_delivery_shortfall: float


class CheckoutSummary(ChargeSummary):
	cash_on_delivery: ChargeSummary


class CatalogItem(TypedDict):
	item_code: str
	title: str
	product: str
	is_listed: bool
	price: float | None
	list_price: float | None
	# The sales UOM `price` buys one of, when it is not the stock UOM.
	unit: str | None
	currency: str
	available_qty: float
	# Drop-shipped or not stock-tracked: sellable whatever available_qty says.
	unlimited: bool
	is_gift_card: bool


class Rating(TypedDict):
	average: float
	count: int


class ProductCard(TypedDict):
	"""A published product as a shopper sees it in a grid. Image paths are site-relative or absolute."""

	id: str
	handle: str
	title: str
	vendor: str | None
	product_type: str | None
	color: str | None
	image: str | None
	hover_image: str | None
	# The request market's currency. `price` is None where the market has no price: not for sale.
	currency: str
	price: float | None
	# `price` is the lowest of several: show it as "From".
	price_varies: bool
	compare_at_price: float | None
	# The sales UOM a price buys one of, when it is not the stock UOM and every size shares it.
	unit: str | None
	available: bool
	is_gift_card: bool
	rating: Rating
	updated_at: str | None


class FacetValue(TypedDict):
	value: str
	# Products with this value under every other selected filter.
	count: int


class OptionFacet(TypedDict):
	name: str
	values: list[FacetValue]


class PriceFacet(TypedDict):
	min: float
	max: float
	# The request market's currency, which `min` and `max` are in.
	currency: str


class ProductFacets(TypedDict):
	brands: list[FacetValue]
	colors: list[FacetValue]
	sizes: list[FacetValue]
	options: list[OptionFacet]
	price: PriceFacet


class ProductPage(TypedDict):
	products: list[ProductCard]
	total: int
	page: int
	page_size: int
	facets: ProductFacets


class SearchResults(ProductPage):
	query: str


class TypeaheadLink(TypedDict):
	title: str
	url: str


class Typeahead(TypedDict):
	query: str
	corrected_query: str | None
	products: list[ProductCard]
	categories: list[TypeaheadLink]


class ProductOptionValue(TypedDict, total=False):
	# `name` is the label in the request language; `value` is the source, the same in every language.
	name: str
	value: str
	# Colour values only: the sibling product's handle, whether it is this one, and its stock and swatch.
	handle: str
	selected: bool
	available: bool
	swatch: dict | None


class ProductOption(TypedDict):
	name: str
	values: list[ProductOptionValue]


class SelectedOption(TypedDict):
	name: str
	value: str


class ProductVariant(TypedDict):
	"""One sellable item of a product: a combination of its non-colour options."""

	id: str
	# `title` is the variant's label in the request language; `size` is its source value.
	title: str
	size: str
	# Select a variant by `options` values: two values can share a translated label.
	options: list[SelectedOption]
	# None where the request market has no price: the variant is unavailable there.
	price: float | None
	compare_at_price: float | None
	# The sales UOM `price` buys one of, when it is not the stock UOM.
	unit: str | None
	available: bool
	# None when the item is sold without stock tracking.
	quantity_available: float | None


class Product(TypedDict):
	"""One colour of a style: sibling colours are the colour option, the other options pick a variant."""

	id: str
	handle: str
	title: str
	vendor: str | None
	color: str | None
	description_html: str
	images: list[str]
	collection: dict | None
	currency: str
	# The lowest variant price; None where the request market prices no variant.
	price: float | None
	# The sales UOM a price buys one of, when it is not the stock UOM and every variant shares it.
	unit: str | None
	available: bool
	is_gift_card: bool
	options: list[ProductOption]
	variants: list[ProductVariant]
	selected_variant_id: str | None
	rating: Rating
	seo: dict
	updated_at: str


class Collection(TypedDict):
	handle: str
	title: str
	description: str
	image: str | None
	seo: dict
	updated_at: str


class MenuItem(TypedDict):
	title: str
	type: str | None
	target: str | None
	url: str | None
	items: list["MenuItem"]


class Menu(TypedDict):
	handle: str
	title: str
	items: list[MenuItem]


class FooterSection(TypedDict):
	title: str
	links: list[dict[str, str]]


class Shop(TypedDict):
	name: str
	description: str
	currency: str
	country: str | None
	logo: str
	favicon: str
	menu: list[MenuItem]
	footer: list[FooterSection]


class Language(TypedDict):
	code: str
	name: str
	endonym: str
	direction: str


class Market(TypedDict):
	"""`default_language` and `languages` are language codes; `countries` are uppercase ISO codes."""

	handle: str
	title: str
	is_primary: bool
	default_language: str
	languages: list[str]
	countries: list[str]


class Localization(TypedDict):
	language: Language
	default_language: Language
	available_languages: list[Language]
	root_prefix: str
	prefix_codes: list[str]
	market: Market | None
	available_markets: list[Market]
	country: str | None


class Country(TypedDict):
	name: str
	title: str


class AddressFormat(TypedDict):
	states: list[str]
	state_label: str
	postcode_label: str


class MarketCountries(TypedDict):
	"""The countries another market sells to. An address there needs a switch to `market`.
	`title` labels the group: the market's name, or "Other countries" for the primary market."""

	market: str
	title: str
	currency: str
	countries: list[Country]


class ContentPage(TypedDict):
	"""A published Shop Web Page. `title` is the page title and `body_html` is sanitized HTML.
	`seo` has `title`, `custom_title` (the merchant set it), `description` and `noindex`, as on Product."""

	handle: str
	title: str
	body_html: str
	seo: dict
	updated_at: str


class ContentPageLink(TypedDict):
	handle: str
	title: str
	updated_at: str


class SitemapEntry(TypedDict):
	handle: str
	updated_at: str


class SitemapPage(TypedDict):
	# Handles of each returned kind.
	total: dict[str, int]
	page: int
	page_size: int


class Sitemap(SitemapPage, total=False):
	"""Only the asked kind, or every kind when none is asked."""

	products: list[SitemapEntry]
	collections: list[SitemapEntry]
	pages: list[SitemapEntry]


class Wishlist(TypedDict):
	products: list[ProductCard]
	count: int


class CheckoutItem(TypedDict):
	item_code: str
	title: str
	qty: float


class CheckoutState(TypedDict):
	cart: str
	# Changes with every checkout change; start_payment can require the version the buyer reviewed.
	version: str
	currency: str
	# The lines this version covers, for a review the buyer approves.
	items: list[CheckoutItem]
	email: str | None
	billing_address: Address | None
	shipping_address: Address | None
	is_store_pickup: bool
	store: str | None
	shipping_option: str | None
	# {"name", "tax_id"} the invoice bills; None for a personal invoice.
	business: dict | None
	summary: CheckoutSummary
	applied_gift_cards: list[AppliedGiftCard]
	gift_card_total: float
	amount_due: float
	digital_only: bool
	contains_gift_card: bool
	cod_refusal_reason: str | None
	dropped_gift_cards: list[DroppedGiftCard]
	po_no: str | None


class ReturnReason(TypedDict):
	name: str
	label: str


class ReturnWindow(TypedDict):
	# The end of the last day, in the store's time zone.
	return_by: datetime
	is_open: bool
	# Units still to return, by item code.
	items: dict[str, float]


class ReturnOptions(TypedDict):
	can_return: bool
	# The first open window to close. Parcels delivered on different days each have their own.
	return_by: datetime | None
	windows: list[ReturnWindow]
	reasons: list[ReturnReason]
	returned_items: list[str]
	eligible: dict[str, float]
	pending_items: list[str]


class TrackingEvent(TypedDict):
	timestamp: datetime
	status: str | None
	location: str | None
	message: str | None


class OrderTracking(TypedDict, total=False):
	has_tracking: bool
	awb: str
	carrier: str | None
	status: str | None
	tracking_url: str | None
	events: list[TrackingEvent]


class ShippingOption(TypedDict):
	id: str
	title: str
	description: str | None
	provider: str | None
	amount: float
	original_amount: float | None
	is_free: bool
	min_delivery_date: str | None
	max_delivery_date: str | None
	phone_required: bool


class ShippingOptions(TypedDict):
	options: list[ShippingOption]
	selected: str | None
	reason: str | None


class PaymentMethod(TypedDict):
	id: str
	title: str
	is_cash_on_delivery: bool
	# The checkout asks for the phone number to charge, such as for M-Pesa.
	collects_phone: bool


class PickupLocation(TypedDict):
	id: str
	title: str
	address_line1: str
	address_line2: str | None
	city: str
	state: str | None
	pincode: str | None
	country: str
	phone: str | None
	directions_url: str | None


class PaymentSession(TypedDict):
	redirect_url: str
	reference_id: str


class PlacedOrder(TypedDict):
	name: str
	link: str
	grand_total: float
	currency: str


class CheckoutPayment(TypedDict):
	"""`phone` is the full number charged, shown only to the cart's owner. `message` and `detail` explain
	a failed payment of a gateway that collects a phone; None otherwise."""

	collects_phone: bool
	reviewed_version: str | None
	phone: str | None
	amount: float
	currency: str
	reason_code: str | None
	message: str | None
	detail: str | None
	# A named receipt stays available after a partial or full refund.
	receipt: str | None
	receipt_label: str | None


class CheckoutResult(TypedDict):
	status: str
	order: PlacedOrder | None
	gateway: str | None
	# None for cash on delivery.
	payment: CheckoutPayment | None


class GiftCardBalance(TypedDict):
	masked_code: str
	last_characters: str
	balance: float
	initial_value: float
	currency: str
	status: str
	status_label: str
	status_tone: str
	redeemable: bool
	expires_on: str | None
	formatted_expires_on: str | None
	formatted_balance: str
	formatted_initial_value: str


class ShopperGiftCardTransaction(TypedDict):
	name: str
	transaction_type: str
	amount: float
	formatted_amount: str
	balance_after: float
	formatted_balance_after: str
	currency: str
	reference_doctype: str | None
	reference_name: str | None
	processed_at: str | None


class ShopperGiftCard(TypedDict):
	name: str
	masked_code: str
	last_characters: str
	status: str
	status_label: str
	status_tone: str
	redeemable: bool
	currency: str
	initial_value: float
	balance: float
	reserved_amount: float
	available_balance: float
	formatted_balance: str
	formatted_initial_value: str
	expires_on: str | None
	formatted_expires_on: str | None
	sales_order: str | None
	recipient_name: str | None
	recipient_email: str | None
	url: str
	transactions: list[ShopperGiftCardTransaction]


class GiftCardRecipientView(TypedDict):
	name: str | None
	email: str | None
	message: str | None


class GiftCardCustomerView(TypedDict):
	name: str


class GiftCardProductView(TypedDict):
	handle: str | None
	title: str
	variant_title: str | None
	image: str | None


class GiftCardView(TypedDict):
	code: str | None
	last_four_characters: str
	masked_code: str
	balance: float
	initial_value: float
	currency: str
	formatted_balance: str
	formatted_initial_value: str
	status: str
	status_label: str
	status_tone: str
	enabled: bool
	redeemable: bool
	expired: bool
	frozen: bool
	scheduled: bool
	expires_on: str | None
	formatted_expires_on: str | None
	send_on: str | None
	formatted_send_on: str
	recipient: GiftCardRecipientView
	customer: GiftCardCustomerView | None
	product: GiftCardProductView | None
	qr_identifier: str | None
	qr_svg: str | None
	pass_url: str | None
	template_suffix: str | None
	url: str
	shop_url: str
