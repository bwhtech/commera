import { random_base64url } from "../encoding.js";
import type { CommeraTransport, RequestContext } from "../transport.js";
import type {
	AppliedCodeCart,
	ApplyCodeKind,
	CheckoutUrlResponse,
	NewCartLine,
	PricedCart,
	SetCartLine,
	UpdateCartLine,
} from "../types/cart.js";

export interface ApplyCodeOptions {
	kind?: ApplyCodeKind | undefined;
}

export interface CartResource {
	get(context?: RequestContext): Promise<PricedCart | null>;
	add_lines(lines: readonly NewCartLine[], context?: RequestContext): Promise<PricedCart>;
	update_lines(lines: readonly UpdateCartLine[], context?: RequestContext): Promise<PricedCart>;
	set_lines(
		lines: readonly SetCartLine[],
		revision?: number | null,
		context?: RequestContext,
	): Promise<PricedCart | null>;
	remove_lines(line_ids: readonly string[], context?: RequestContext): Promise<PricedCart>;
	add_discount_code(code: string, context?: RequestContext): Promise<PricedCart>;
	remove_discount_code(code: string, context?: RequestContext): Promise<PricedCart>;
	apply_code(
		code: string,
		options?: ApplyCodeOptions,
		context?: RequestContext,
	): Promise<AppliedCodeCart>;
	remove_gift_card(gift_card_id: string, context?: RequestContext): Promise<PricedCart>;
	adopt(context?: RequestContext): Promise<PricedCart | null>;
	get_checkout_url(context?: RequestContext): Promise<string>;
}

/** Generate a 43-char URL-safe guest cart token accepted by X-Commera-Cart-Token. */
export function generate_cart_token(): string {
	return random_base64url(32);
}

export function create_cart_resource(transport: CommeraTransport): CartResource {
	return {
		get(context) {
			return transport.get<PricedCart | null>("cart.get_cart", undefined, context);
		},
		add_lines(lines, context) {
			return transport.post<PricedCart>("cart.add_lines", { lines }, context);
		},
		update_lines(lines, context) {
			return transport.post<PricedCart>("cart.update_lines", { lines }, context);
		},
		set_lines(lines, revision, context) {
			return transport.post<PricedCart | null>("cart.set_lines", { lines, revision }, context);
		},
		remove_lines(line_ids, context) {
			return transport.post<PricedCart>("cart.remove_lines", { line_ids }, context);
		},
		add_discount_code(code, context) {
			return transport.post<PricedCart>("cart.add_discount_code", { code }, context);
		},
		remove_discount_code(code, context) {
			return transport.post<PricedCart>("cart.remove_discount_code", { code }, context);
		},
		apply_code(code, options, context) {
			return transport.post<AppliedCodeCart>(
				"cart.apply_code",
				{ code, kind: options?.kind },
				context,
			);
		},
		remove_gift_card(gift_card_id, context) {
			return transport.post<PricedCart>("cart.remove_gift_card", { gift_card_id }, context);
		},
		adopt(context) {
			return transport.post<PricedCart | null>("cart.adopt_cart", {}, context);
		},
		async get_checkout_url(context) {
			const { path } = await transport.post<CheckoutUrlResponse>(
				"cart.get_checkout_url",
				{},
				context,
			);
			return transport.asset_url(path);
		},
	};
}
