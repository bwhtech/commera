import type { AppliedGiftCard } from "./cart.js";
import type { ProductCard } from "./catalog.js";
import type { Address, Charge, Stage, TaxSummary } from "./common.js";

export interface CustomerProfile {
	email: string;
	first_name: string;
	last_name: string | null;
	full_name: string;
	phone: string | null;
}

export interface UpdateProfileInput {
	first_name: string;
	last_name?: string | null | undefined;
	phone?: string | null | undefined;
}

export interface CustomerAddress extends Address {
	recipient_name: string | null;
	address_type: "Billing" | "Shipping" | (string & {});
	email_id: string | null;
	is_primary_address: boolean;
	is_shipping_address: boolean;
	plugin_fields: Record<string, unknown>;
}

export interface SaveAddressInput {
	name?: string | undefined;
	address_title?: string | undefined;
	address_type?: "Billing" | "Shipping" | (string & {}) | undefined;
	address_line1: string;
	address_line2?: string | null | undefined;
	city: string;
	state?: string | null | undefined;
	pincode?: string | null | undefined;
	country: string;
	phone?: string | null | undefined;
	email_id?: string | null | undefined;
	is_primary_address?: boolean | undefined;
	is_shipping_address?: boolean | undefined;
	plugin_fields?: Record<string, unknown> | undefined;
}

export interface DiscountAllocation {
	discount: string;
	code: string | null;
	title: string;
	discount_class: string;
	amount: number;
	line: number | null;
}

export interface OrderLine {
	line_id: string;
	item_code: string;
	title: string;
	size: string | null;
	qty: number;
	delivered_qty: number;
	rate: number;
	amount: number;
	image: string | null;
	is_gift_card: boolean;
	discount: number;
	attributes: Record<string, string>;
}

export interface ShopperOrder {
	name: string | number;
	customer: string;
	customer_name: string;
	email: string | null;
	phone: string | null;
	shipping_address: Address | null;
	placed_on: string;
	order_type: string;
	currency: string;
	total: number;
	net_total: number;
	grand_total: number;
	rounded_total: number;
	rounding_adjustment: number;
	base_grand_total: number;
	base_rounded_total: number;
	payment_mode: string | null;
	payment_state: string;
	payment_receipt: string | null;
	payment_receipt_label: string | null;
	is_paid: boolean;
	is_cancelled: boolean;
	status: string | null;
	stage: Stage;
	shipping: number;
	cod_charge: number;
	plugin_fees: Charge[];
	taxes: Charge[];
	tax_summary: TaxSummary;
	items: OrderLine[];
	plugin_fields: Record<string, unknown>;
	discounts: DiscountAllocation[];
	gift_card_amount: number;
	applied_gift_cards: AppliedGiftCard[];
	attributes: Record<string, string>;
}

export interface ShopperOrderDetail extends ShopperOrder {
	access: string;
}

export interface OrderListParams {
	page?: number | undefined;
	page_size?: number | undefined;
}

export interface ShopperOrderPage {
	orders: ShopperOrder[];
	total: number;
	page: number;
	page_size: number;
}

export interface ReturnReason {
	name: string;
	label: string;
}

export interface ReturnWindow {
	return_by: string;
	is_open: boolean;
	items: Record<string, number>;
}

export interface ReturnOptions {
	can_return: boolean;
	return_by: string | null;
	windows: ReturnWindow[];
	reasons: ReturnReason[];
	returned_items: string[];
	eligible: Record<string, number>;
	pending_items: string[];
}

export interface ReturnItemInput {
	item_code: string;
	qty: number;
	reason: string;
	comment?: string | undefined;
}

export interface TrackingEvent {
	timestamp: string;
	status: string | null;
	location: string | null;
	message: string | null;
}

export interface OrderTracking {
	has_tracking?: boolean;
	awb?: string;
	carrier?: string | null;
	status?: string | null;
	tracking_url?: string | null;
	events?: TrackingEvent[];
}

export interface SendOrderLinkInput {
	order_number: string;
	email: string;
}

export interface Wishlist {
	products: ProductCard[];
	count: number;
}

export interface GiftCardBalance {
	masked_code: string;
	last_characters: string;
	balance: number;
	initial_value: number;
	currency: string;
	status: string;
	status_label: string;
	status_tone: string;
	redeemable: boolean;
	expires_on: string | null;
	formatted_expires_on: string | null;
	formatted_balance: string;
	formatted_initial_value: string;
}

export interface ShopperGiftCardTransaction {
	name: string;
	transaction_type: string;
	amount: number;
	formatted_amount: string;
	balance_after: number;
	formatted_balance_after: string;
	currency: string;
	reference_doctype: string | null;
	reference_name: string | null;
	processed_at: string | null;
}

export interface ShopperGiftCard {
	name: string;
	masked_code: string;
	last_characters: string;
	status: string;
	status_label: string;
	status_tone: string;
	redeemable: boolean;
	currency: string;
	initial_value: number;
	balance: number;
	reserved_amount: number;
	available_balance: number;
	formatted_balance: string;
	formatted_initial_value: string;
	expires_on: string | null;
	formatted_expires_on: string | null;
	sales_order: string | null;
	recipient_name: string | null;
	recipient_email: string | null;
	url: string;
	transactions: ShopperGiftCardTransaction[];
}

export interface GiftCardRecipientView {
	name: string | null;
	email: string | null;
	message: string | null;
}

export interface GiftCardCustomerView {
	name: string;
}

export interface GiftCardProductView {
	handle: string | null;
	title: string;
	variant_title: string | null;
	image: string | null;
}

export interface GiftCardView {
	code: string | null;
	last_four_characters: string;
	masked_code: string;
	balance: number;
	initial_value: number;
	currency: string;
	formatted_balance: string;
	formatted_initial_value: string;
	status: string;
	status_label: string;
	status_tone: string;
	enabled: boolean;
	redeemable: boolean;
	expired: boolean;
	frozen: boolean;
	scheduled: boolean;
	expires_on: string | null;
	formatted_expires_on: string | null;
	send_on: string | null;
	formatted_send_on: string;
	recipient: GiftCardRecipientView;
	customer: GiftCardCustomerView | null;
	product: GiftCardProductView | null;
	qr_identifier: string | null;
	qr_svg: string | null;
	pass_url: string | null;
	template_suffix: string | null;
	url: string;
	shop_url: string;
}
