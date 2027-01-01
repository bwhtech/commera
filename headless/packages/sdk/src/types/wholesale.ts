import type { CheckoutSummary } from "./checkout.js";

export interface B2bApplicationInput {
	company_name: string;
	notes?: string | undefined;
}

export interface B2bApplicationResult {
	status: string;
	company_name: string;
}

export interface SetCheckoutPoNumberInput {
	po_no?: string | null | undefined;
	expected_version?: string | undefined;
}

export interface CheckoutPoNumberResult {
	po_no: string;
	version: string;
}

export type QuoteStatus = "Requested" | "Quoted" | "Accepted" | "Declined" | "Superseded" | "Expired";
export type QuoteStatusFilter = "all" | "requested" | "quoted" | "accepted" | "closed";

export interface QuoteLineInput {
	item_code: string;
	qty: number;
	attributes?: Record<string, string> | undefined;
}

export interface RequestQuoteInput {
	po_no?: string | undefined;
	needed_by?: string | undefined;
	buyer_note?: string | undefined;
	billing_address?: string | undefined;
	shipping_address?: string | undefined;
	lines?: readonly QuoteLineInput[] | undefined;
}

export interface BuyerQuotesParams {
	status?: QuoteStatusFilter | undefined;
	page?: number | undefined;
	page_size?: number | undefined;
}

export interface QuoteSummary {
	name: string;
	display_id: string;
	status: QuoteStatus | (string & {});
	customer: string;
	customer_name: string;
	company_name: string;
	date: string;
	valid_till: string | null;
	po_no: string | null;
	currency: string;
	grand_total: number;
	item_count: number;
	unit_count: number;
	first_item_title: string;
	first_item_image: string | null;
	sales_order: string | null;
	is_revised: boolean;
}

export interface ReadyQuote {
	name: string;
	display_id: string;
	valid_till: string | null;
}

export interface BuyerQuotesPage {
	quotes: QuoteSummary[];
	total: number;
	all_total: number;
	page?: number;
	page_size?: number;
	counts: Partial<Record<QuoteStatusFilter, number>>;
	ready_quotes: ReadyQuote[];
	filter: QuoteStatusFilter | (string & {});
}

export interface QuoteItem {
	name: string;
	item_code: string;
	title: string;
	image: string | null;
	qty: number;
	list_rate: number;
	rate: number;
	amount: number;
	attributes: Record<string, string>;
}

export interface QuoteAddressSummary {
	name: string;
	title: string;
	lines: string[];
}

export interface LatestQuoteRef {
	name: string;
	display_id: string;
	ready: boolean;
}

export interface QuoteRevisionLineDiff {
	item_code: string;
	item_name: string;
	kind: "added" | "changed" | (string & {});
	old_rate?: number;
	new_rate?: number;
	old_qty?: number;
	new_qty?: number;
}

export interface QuoteRevisionChanges {
	previous_name: string;
	previous_display_id: string;
	old_total: number;
	new_total: number;
	delta: number;
	lines: QuoteRevisionLineDiff[];
}

export interface QuotePaymentMethod {
	id: string;
	title: string;
	is_cod: boolean;
	collects_phone: boolean;
}

export interface QuoteSavedAddress {
	name: string;
	label: string;
}

export interface QuoteCheckoutContext {
	payment_methods: QuotePaymentMethod[];
	needs_address: boolean;
	saved_addresses: QuoteSavedAddress[];
	address_error?: string;
}

export interface QuoteDetail {
	name: string;
	display_id: string;
	status: QuoteStatus | (string & {});
	docstatus: number;
	customer: string;
	customer_name: string;
	company_name: string;
	contact_email: string;
	date: string;
	valid_till: string | null;
	needed_by: string | null;
	po_no: string;
	require_po: boolean;
	buyer_note: string;
	merchant_note: string;
	currency: string;
	shipping_charge: number;
	subtotal: number;
	savings: number;
	tax: number;
	grand_total: number;
	summary: CheckoutSummary;
	billing_address: QuoteAddressSummary | null;
	shipping_address: QuoteAddressSummary | null;
	is_estimate: boolean;
	sales_order: string | null;
	order_link: string | null;
	superseded_by: string | null;
	latest_quote: LatestQuoteRef | null;
	revision: QuoteRevisionChanges | null;
	can_edit: boolean;
	can_send: boolean;
	can_revise: boolean;
	can_decline: boolean;
	can_pay: boolean;
	items: QuoteItem[];
	checkout?: QuoteCheckoutContext;
}

export interface StartQuotePaymentInput {
	quote_name: string;
	payment_mode?: string | undefined;
	po_no?: string | undefined;
	expected_total?: number | undefined;
	payment_phone?: string | undefined;
	billing_address?: string | undefined;
	shipping_address?: string | undefined;
}

export interface QuotePaymentSession {
	order_url: string;
	reference_id: string;
}

export interface DeclineQuoteInput {
	quote_name: string;
	reason?: string | undefined;
}
