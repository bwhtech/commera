import { exchange_code, OAUTH_CALLBACK_PATH } from "@commera/sdk/oauth";
import type { APIRoute } from "astro";

import { CART_COOKIE, get_base_client, get_site_url } from "../../lib/commera.js";
import { read_env } from "../../lib/env.js";
import {
	consume_oauth_state,
	is_oauth_configured,
	sanitize_return_to,
	write_session,
} from "../../lib/session.js";

export const GET: APIRoute = async ({ cookies, request, url, redirect }) => {
	const client_id = read_env("COMMERA_OAUTH_CLIENT_ID");
	const client_secret = read_env("COMMERA_OAUTH_CLIENT_SECRET");
	if (!is_oauth_configured() || !client_id || !client_secret) {
		return new Response("Customer OAuth is not configured.", { status: 404 });
	}

	const code = url.searchParams.get("code");
	const state = url.searchParams.get("state");
	const pending = await consume_oauth_state(cookies);
	const site_url = get_site_url(request);

	if (!code || !pending || pending.state !== state) {
		return redirect("/account?error=oauth_state_mismatch", 302);
	}

	const base = get_base_client();
	let tokens;
	try {
		tokens = await exchange_code({
			base_url: base.base_url,
			client_id,
			client_secret,
			code,
			code_verifier: pending.code_verifier,
			redirect_uri: `${site_url}${OAUTH_CALLBACK_PATH}`,
		});
	} catch {
		return redirect("/account?error=oauth_exchange_failed", 302);
	}

	await write_session(cookies, tokens, request);

	const guest_cart_token = cookies.get(CART_COOKIE)?.value;
	if (guest_cart_token) {
		try {
			await base
				.with_context({ access_token: tokens.access_token, cart_token: guest_cart_token })
				.cart.adopt();
			cookies.delete(CART_COOKIE, { path: "/" });
		} catch {
			// Keep the guest cart cookie intact if adoption fails so the shopper does not lose items.
		}
	}

	return redirect(sanitize_return_to(pending.return_to, site_url), 302);
};
