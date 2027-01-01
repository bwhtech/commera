import type { APIRoute } from "astro";

import { get_shopper_client } from "../../lib/commera.js";

export const GET: APIRoute = async ({ cookies, request, url, clientAddress }) => {
	const query = url.searchParams.get("q")?.trim() ?? "";
	if (!query) {
		return Response.json({ query: "", corrected_query: null, products: [], categories: [] });
	}
	const limit = Math.min(20, Math.max(1, Number.parseInt(url.searchParams.get("limit") ?? "6", 10) || 6));
	const commera = await get_shopper_client(cookies, request, { client_address: clientAddress });
	const typeahead = await commera.search.get_typeahead(query, limit);
	return Response.json(typeahead);
};
