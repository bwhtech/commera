import { revoke_token } from "@commera/sdk/oauth";
import type { APIRoute } from "astro";

import { get_commera_base_url } from "../../lib/commera.js";
import { read_env } from "../../lib/env.js";
import { clear_session, read_session } from "../../lib/session.js";

export const POST: APIRoute = async ({ cookies, redirect }) => {
	const session = await read_session(cookies);
	clear_session(cookies);

	const client_id = read_env("COMMERA_OAUTH_CLIENT_ID");
	const client_secret = read_env("COMMERA_OAUTH_CLIENT_SECRET");
	if (session && client_id && client_secret) {
		await revoke_token({
			base_url: get_commera_base_url(),
			client_id,
			client_secret,
			token: session.refresh_token,
		}).catch(() => undefined);
	}

	return redirect("/", 303);
};
