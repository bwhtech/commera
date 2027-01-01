import { is_commera_error } from "@commera/sdk";
import type { APIRoute } from "astro";

import { get_shopper_context } from "../../lib/commera.js";

const SESSION_RETRY_MESSAGE = "Your session could not be refreshed. Please try again.";

export const POST: APIRoute = async ({ cookies, request, redirect, clientAddress }) => {
	const accept = request.headers.get("accept") ?? "";
	const as_json = accept.includes("application/json");
	const ctx = await get_shopper_context(cookies, request, { client_address: clientAddress });
	if (ctx.session_refresh_failed) {
		if (as_json) {
			return Response.json(
				{ error: SESSION_RETRY_MESSAGE },
				{ status: 503, headers: { "Retry-After": "5" } },
			);
		}
		return new Response(SESSION_RETRY_MESSAGE, {
			status: 503,
			headers: { "Retry-After": "5", "Content-Type": "text/plain; charset=utf-8" },
		});
	}

	try {
		const checkout_url = await ctx.client.cart.get_checkout_url();
		if (as_json) {
			return Response.json({ checkout_url });
		}
		return redirect(checkout_url, 303);
	} catch (error) {
		const message = is_commera_error(error) ? error.message : "Could not start checkout.";
		const status = is_commera_error(error) && error.status >= 400 ? error.status : 500;
		if (as_json) {
			return Response.json({ error: message }, { status });
		}
		return redirect(`/cart?error=${encodeURIComponent(message)}`, 303);
	}
};
