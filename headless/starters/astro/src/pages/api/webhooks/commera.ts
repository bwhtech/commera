import { parse_webhook_request, WebhookVerificationError } from "@commera/sdk/webhooks";
import type { APIRoute } from "astro";

import { storefront_cache } from "../../../lib/cache.js";
import { read_env } from "../../../lib/env.js";

export const POST: APIRoute = async ({ request }) => {
	const secret = read_env("COMMERA_WEBHOOK_SECRET");
	if (!secret) {
		return new Response(null, { status: 404 });
	}

	try {
		const event = await parse_webhook_request(request, { secret });
		const { tags, cleared_entries } = storefront_cache.invalidate_event(event);
		return Response.json({
			received: true,
			event_id: event.id,
			event: event.event,
			invalidated_tags: tags,
			cleared_entries,
		});
	} catch (error) {
		if (error instanceof WebhookVerificationError) {
			return Response.json({ error: error.message, code: error.code }, { status: error.status });
		}
		throw error;
	}
};
