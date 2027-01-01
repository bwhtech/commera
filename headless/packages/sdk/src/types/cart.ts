import type { Charge, TaxSummary } from "./common.js";

export interface NewCartLine {
	item_code: string;
	qty?: number | undefined;
	attributes?: Record<string, string> | undefined;
}

export interface UpdateCartLine {
	line_id: string;
	qty: number;
}

export type SetCartLine =
	| {
			line_id: string;
			qty: number;
	  }
	| {
			line_id?: undefined;
			item_code: string;
			qty: number;
			attributes?: Record<string, string> | undefined;
	  };

export interface CartLineProduct {
	handle: string;
	title: string;
	variant_title: string;
	image: string | null;
	is_gift_card: boolean;
}

export interface PricedCartLine {
	line_id: string;
	item_code: string;
	title: string;
	qty: number;
	selected: boolean;
	attributes: Record<string, string>;
	price: number;
	rate: number;
	code_discount: number;
	discount: string | null;
	amount: number;
	available: boolean;
	product: CartLineProduct | null;
	quantity_available: number | null;
}

export interface DiscountRow {
	label: string | null;
	amount: number;
}

export interface CartDiscountCode {
	code: string;
	title: string;
	discount_class?: string | null;
	applied: boolean;
	reason: string | null;
	removed?: boolean;
}

export interface AutomaticDiscount {
	title: string;
	amount: number;
}

export interface EstimatedTax {
	label: string;
	total: number;
}

export interface AppliedGiftCard {
	gift_card: string;
	masked_code: string;
	last_characters: string;
	amount: number;
	balance: number;
	remaining_balance: number;
	currency: string;
}

export interface DroppedGiftCard {
	gift_card: string;
	masked_code: string;
	last_characters: string;
	reason: string;
	removed: boolean;
}

export interface PricedCart {
	name: string;
	version: string;
	revision: number;
	attributes: Record<string, string>;
	market: string | null;
	currency: string;
	discount_codes: CartDiscountCode[];
	applied_gift_cards: AppliedGiftCard[];
	dropped_gift_cards?: DroppedGiftCard[];
	automatic_discounts: AutomaticDiscount[];
	lines: PricedCartLine[];
	total_quantity: number;
	discounts: DiscountRow[];
	subtotal: number;
	order_discount: number;
	total: number;
	gift_card_total: number;
	amount_due: number;
	digital_only: boolean;
	contains_gift_card: boolean;
	items_total?: number;
	taxes?: Charge[];
	tax_summary?: TaxSummary;
	estimated_tax: EstimatedTax | null;
	free_delivery_above: number | null;
	free_delivery_shortfall: number;
}

export type ApplyCodeKind = "auto" | "discount" | "gift_card";

export interface AppliedCodeCart extends PricedCart {
	applied_kind: "discount" | "gift_card" | (string & {});
}

export interface CheckoutUrlResponse {
	path: string;
}
