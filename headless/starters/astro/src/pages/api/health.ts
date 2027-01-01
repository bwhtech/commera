import type { APIRoute } from "astro";

import { storefront_cache } from "../../lib/cache.js";

export const GET: APIRoute = async () => {
	return Response.json({ ok: true, cache_entries: storefront_cache.size });
};
