import type { CommeraTransport, RequestContext } from "../transport.js";
import type {
	B2bApplicationInput,
	B2bApplicationResult,
	BuyerQuotesPage,
	BuyerQuotesParams,
	CheckoutPoNumberResult,
	DeclineQuoteInput,
	QuoteDetail,
	QuotePaymentSession,
	RequestQuoteInput,
	SetCheckoutPoNumberInput,
	StartQuotePaymentInput,
} from "../types/wholesale.js";

export interface WholesaleResource {
	apply(input: B2bApplicationInput, context?: RequestContext): Promise<B2bApplicationResult>;
	set_checkout_po_number(
		input: SetCheckoutPoNumberInput,
		context?: RequestContext,
	): Promise<CheckoutPoNumberResult>;
	request_quote(input?: RequestQuoteInput, context?: RequestContext): Promise<QuoteDetail>;
	list_quotes(params?: BuyerQuotesParams, context?: RequestContext): Promise<BuyerQuotesPage>;
	get_quote(quote_name: string, context?: RequestContext): Promise<QuoteDetail>;
	start_quote_payment(
		input: StartQuotePaymentInput,
		context?: RequestContext,
	): Promise<QuotePaymentSession>;
	decline_quote(input: DeclineQuoteInput, context?: RequestContext): Promise<QuoteDetail>;
}

export function create_wholesale_resource(transport: CommeraTransport): WholesaleResource {
	return {
		apply(input, context) {
			return transport.post<B2bApplicationResult>(
				"wholesale.apply_for_b2b",
				{ company_name: input.company_name, notes: input.notes },
				context,
			);
		},
		set_checkout_po_number(input, context) {
			return transport.post<CheckoutPoNumberResult>(
				"wholesale.set_checkout_po_number",
				{ po_no: input.po_no, expected_version: input.expected_version },
				context,
			);
		},
		request_quote(input = {}, context) {
			return transport.post<QuoteDetail>(
				"wholesale.request_quote",
				{
					po_no: input.po_no,
					needed_by: input.needed_by,
					buyer_note: input.buyer_note,
					billing_address: input.billing_address,
					shipping_address: input.shipping_address,
					lines: input.lines,
				},
				context,
			);
		},
		list_quotes(params, context) {
			return transport.get<BuyerQuotesPage>(
				"wholesale.get_buyer_quotes",
				params
					? {
							status: params.status,
							page: params.page,
							page_size: params.page_size,
						}
					: undefined,
				context,
			);
		},
		get_quote(quote_name, context) {
			return transport.get<QuoteDetail>("wholesale.get_buyer_quote", { quote_name }, context);
		},
		async start_quote_payment(input, context) {
			const session = await transport.post<QuotePaymentSession>(
				"wholesale.start_quote_payment",
				{
					quote_name: input.quote_name,
					payment_mode: input.payment_mode,
					po_no: input.po_no,
					expected_total: input.expected_total,
					payment_phone: input.payment_phone,
					billing_address: input.billing_address,
					shipping_address: input.shipping_address,
				},
				context,
			);
			return {
				...session,
				order_url: transport.asset_url(session.order_url),
			};
		},
		decline_quote(input, context) {
			return transport.post<QuoteDetail>(
				"wholesale.decline_quote",
				{ quote_name: input.quote_name, reason: input.reason },
				context,
			);
		},
	};
}
