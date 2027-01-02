import type { CommeraTransport, RequestContext } from "../transport.js";
import type { CardTypeahead, ProductCard, Typeahead } from "../types/catalog.js";

export interface SearchResource {
	get_typeahead(query: string, limit?: number, context?: RequestContext): Promise<Typeahead>;
	get_typeahead_cards(
		query: string,
		limit?: number,
		context?: RequestContext,
	): Promise<CardTypeahead>;
	get_recommendations(
		handle: string,
		limit?: number,
		context?: RequestContext,
	): Promise<ProductCard[]>;
}

export function create_search_resource(transport: CommeraTransport): SearchResource {
	return {
		get_typeahead(query, limit, context) {
			return transport.get<Typeahead>("search.get_typeahead", { query, limit }, context);
		},
		get_typeahead_cards(query, limit, context) {
			return transport.get<CardTypeahead>("search.get_typeahead_cards", { query, limit }, context);
		},
		get_recommendations(handle, limit, context) {
			return transport.get<ProductCard[]>(
				"search.get_recommendations",
				{ handle, limit },
				context,
			);
		},
	};
}
