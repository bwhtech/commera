import type { AppliedGiftCard, DiscountRow, DroppedGiftCard } from "./cart.js";
import type { Address, Charge, TaxSummary } from "./common.js";

export interface ChargeSummary {
	subtotal: number;
	items_total: number;
	discounts: DiscountRow[];
	shipping_discounts: DiscountRow[];
	shipping: number;
	cod_charge: number;
	plugin_fees: Charge[];
	taxes: Charge[];
	tax_summary: TaxSummary;
	discount_amount: number;
	rounding_adjustment: number;
	total: number;
	applied_gift_cards: AppliedGiftCard[];
	gift_card_total: number;
	amount_due: number;
	free_delivery_above: number | null;
	free_delivery_shortfall: number;
}

export interface CheckoutSummary extends ChargeSummary {
	cash_on_delivery: ChargeSummary;
}

export interface CheckoutItem {
	item_code: string;
	title: string;
	qty: number;
}

export interface CheckoutBusiness {
	name: string;
	tax_id?: string | null | undefined;
}

export interface CheckoutAddressInput {
	first_name?: string | undefined;
	last_name?: string | undefined;
	address_line1: string;
	address_line2?: string | undefined;
	city: string;
	state?: string | undefined;
	pincode?: string | undefined;
	country: string;
	phone?: string | undefined;
}

export interface SetCheckoutAddressesInput {
	billing_address: CheckoutAddressInput | string;
	shipping_address?: CheckoutAddressInput | string | null | undefined;
	email?: string | undefined;
	business?: CheckoutBusiness | null | undefined;
}

export interface SetStorePickupInput {
	warehouse: string;
	email?: string | undefined;
	business?: CheckoutBusiness | null | undefined;
}

export interface StartPaymentInput {
	payment_method: string;
	expected_total?: number | undefined;
	expected_version?: string | undefined;
	payment_phone?: string | undefined;
}

export interface CaptureCheckoutEmailInput {
	email?: string | undefined;
	customer_name?: string | undefined;
}

export interface CheckoutState {
	cart: string;
	version: string;
	currency: string;
	items: CheckoutItem[];
	email: string | null;
	billing_address: Address | null;
	shipping_address: Address | null;
	is_store_pickup: boolean;
	store: string | null;
	shipping_option: string | null;
	business: CheckoutBusiness | null;
	summary: CheckoutSummary;
	applied_gift_cards: AppliedGiftCard[];
	gift_card_total: number;
	amount_due: number;
	digital_only: boolean;
	contains_gift_card: boolean;
	cod_refusal_reason: string | null;
	dropped_gift_cards: DroppedGiftCard[];
	po_no: string | null;
}

export interface PickupLocation {
	id: string;
	title: string;
	address_line1: string;
	address_line2: string | null;
	city: string;
	state: string | null;
	pincode: string | null;
	country: string;
	phone: string | null;
	directions_url: string | null;
}

export interface ShippingOption {
	id: string;
	title: string;
	description: string | null;
	provider: string | null;
	amount: number;
	original_amount: number | null;
	is_free: boolean;
	min_delivery_date: string | null;
	max_delivery_date: string | null;
	phone_required: boolean;
}

export type ShippingOptionsReason =
	| "digital_only"
	| "store_pickup"
	| "connector_missing"
	| "address_missing"
	| "unavailable";

export interface ShippingOptions {
	options: ShippingOption[];
	selected: string | null;
	reason: ShippingOptionsReason | (string & {}) | null;
}

export interface PaymentMethod {
	id: string;
	title: string;
	is_cash_on_delivery: boolean;
	collects_phone: boolean;
}

export interface PaymentSession {
	redirect_url: string;
	reference_id: string;
}

export interface PlacedOrder {
	name: string;
	link: string;
	grand_total: number;
	currency: string;
}

export interface CheckoutPayment {
	collects_phone: boolean;
	reviewed_version: string | null;
	phone: string | null;
	amount: number;
	currency: string;
	reason_code: string | null;
	message: string | null;
	detail: string | null;
	receipt: string | null;
	receipt_label: string | null;
}

export interface CheckoutResult {
	status: string;
	order: PlacedOrder | null;
	gateway: string | null;
	payment: CheckoutPayment | null;
}
