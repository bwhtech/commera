import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";

import { CommeraError } from "../src/index.js";
import {
	create_pkce_pair,
	exchange_code,
	get_sign_in_url,
	is_token_expired,
	refresh_tokens,
	revoke_token,
} from "../src/oauth/index.js";

describe("@commera/sdk/oauth", () => {
	it("generates a valid RFC 7636 S256 PKCE pair and state", async () => {
		const pair = await create_pkce_pair();
		const expected_challenge = createHash("sha256")
			.update(pair.code_verifier)
			.digest("base64url");

		expect(pair.code_verifier).toMatch(/^[A-Za-z0-9_-]{43}$/);
		expect(pair.code_challenge).toBe(expected_challenge);
		expect(pair.code_challenge_method).toBe("S256");
		expect(pair.state).toMatch(/^[A-Za-z0-9_-]{22}$/);
	});

	it("builds the /storefront-login sign-in URL with locale and prompt", () => {
		const url = new URL(
			get_sign_in_url({
				public_url: "https://store.example.com/",
				client_id: "client_123",
				redirect_uri: "https://shop.example.com/account/authorize",
				code_challenge: "challenge_abc",
				state: "state_xyz",
				locale: "ar",
				force_login: true,
			}),
		);

		expect(url.origin).toBe("https://store.example.com");
		expect(url.pathname).toBe("/storefront-login");
		expect(url.searchParams.get("_lang")).toBe("ar");
		expect(url.searchParams.get("prompt")).toBe("login");

		const redirect_to = url.searchParams.get("redirect-to") ?? "";
		expect(redirect_to.startsWith("/api/method/frappe.integrations.oauth2.authorize?")).toBe(true);
		const authorize_params = new URLSearchParams(redirect_to.split("?")[1]);
		expect(authorize_params.get("client_id")).toBe("client_123");
		expect(authorize_params.get("code_challenge")).toBe("challenge_abc");
		expect(authorize_params.get("code_challenge_method")).toBe("S256");
		expect(authorize_params.get("redirect_uri")).toBe("https://shop.example.com/account/authorize");
		expect(authorize_params.get("response_type")).toBe("code");
		expect(authorize_params.get("scope")).toBe("openid all");
		expect(authorize_params.get("state")).toBe("state_xyz");
	});

	it("exchanges, refreshes, and revokes OAuth tokens without following redirects", async () => {
		const sent: Array<{ url: string; form: URLSearchParams; redirect?: RequestRedirect }> = [];
		const fetch_fn = async (input: string | URL | Request, init?: RequestInit) => {
			sent.push({
				url: String(input),
				form: new URLSearchParams(String(init?.body ?? "")),
				...(init?.redirect !== undefined ? { redirect: init.redirect } : {}),
			});
			if (String(input).endsWith("revoke_token")) {
				return new Response(null, { status: 200 });
			}
			return new Response(
				JSON.stringify({
					access_token: "acc_123",
					refresh_token: "ref_456",
					token_type: "Bearer",
					expires_in: 3600,
				}),
				{ status: 200, headers: { "Content-Type": "application/json" } },
			);
		};

		const base_config = {
			base_url: "https://store.example.com",
			client_id: "cid",
			client_secret: "csecret",
			fetch: fetch_fn,
		};

		const tokens = await exchange_code({
			...base_config,
			code: "auth_code",
			code_verifier: "verifier_1",
			redirect_uri: "https://shop.example.com/account/authorize",
		});

		expect(tokens.access_token).toBe("acc_123");
		expect(tokens.refresh_token).toBe("ref_456");
		expect(is_token_expired(tokens)).toBe(false);
		expect(is_token_expired({ expires_at: Date.now() + 10_000 }, 60_000)).toBe(true);
		expect(is_token_expired({ expires_at: Number.NaN })).toBe(true);

		await refresh_tokens({ ...base_config, refresh_token: "ref_456" });
		await revoke_token({ ...base_config, token: "ref_456" });

		expect(sent.map((entry) => entry.url)).toEqual([
			"https://store.example.com/api/method/frappe.integrations.oauth2.get_token",
			"https://store.example.com/api/method/frappe.integrations.oauth2.get_token",
			"https://store.example.com/api/method/frappe.integrations.oauth2.revoke_token",
		]);
		expect(sent.every((entry) => entry.redirect === "error")).toBe(true);
		expect(sent[0]?.form.get("grant_type")).toBe("authorization_code");
		expect(sent[0]?.form.get("code_verifier")).toBe("verifier_1");
		expect(sent[1]?.form.get("grant_type")).toBe("refresh_token");
		expect(sent[2]?.form.get("token_type_hint")).toBe("refresh_token");
	});

	it("throws CommeraError when OAuth token exchange fails", async () => {
		await expect(
			exchange_code({
				base_url: "https://store.example.com",
				client_id: "cid",
				client_secret: "csecret",
				code: "bad",
				code_verifier: "v",
				redirect_uri: "https://shop.example.com/account/authorize",
				fetch: async () =>
					new Response(JSON.stringify({ error: "invalid_grant" }), {
						status: 400,
						headers: { "Content-Type": "application/json" },
					}),
			}),
		).rejects.toBeInstanceOf(CommeraError);
	});
});
