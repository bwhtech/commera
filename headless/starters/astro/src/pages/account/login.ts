import { create_pkce_pair, get_sign_in_url, OAUTH_CALLBACK_PATH } from "@commera/sdk/oauth";
import type { APIRoute } from "astro";

import { get_commera_public_url, get_site_url } from "../../lib/commera.js";
import { read_env } from "../../lib/env.js";
import { is_oauth_configured, sanitize_return_to, write_oauth_state } from "../../lib/session.js";

export const GET: APIRoute = async ({ cookies, request, url, redirect }) => {
	const client_id = read_env("COMMERA_OAUTH_CLIENT_ID");
	if (!is_oauth_configured() || !client_id) {
		return new Response("Customer OAuth is not configured.", { status: 404 });
	}
	const site_url = get_site_url(request);
	const return_to = sanitize_return_to(url.searchParams.get("return_to"), site_url);

	const pkce = await create_pkce_pair();
	await write_oauth_state(
		cookies,
		{
			code_verifier: pkce.code_verifier,
			state: pkce.state,
			return_to,
		},
		request,
	);

	const sign_in_url = get_sign_in_url({
		public_url: get_commera_public_url(),
		client_id,
		redirect_uri: `${site_url}${OAUTH_CALLBACK_PATH}`,
		code_challenge: pkce.code_challenge,
		state: pkce.state,
	});

	return redirect(sign_in_url, 302);
};
