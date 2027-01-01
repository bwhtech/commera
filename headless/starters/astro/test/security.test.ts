import { create_commera } from "@commera/sdk";
import type { AstroCookies } from "astro";
import { afterEach, describe, expect, it, vi } from "vitest";

import { storefront_cache } from "../src/lib/cache.js";
import {
	get_buyer_ip,
	load_catalog_data,
	parse_cart_qty,
	sanitize_page,
	sanitize_sort,
	type ShopperRequestContext,
} from "../src/lib/commera.js";
import {
	clear_refresh_cache,
	resolve_session_access_token,
	sanitize_return_to,
	seal_json,
	SESSION_COOKIE,
} from "../src/lib/session.js";

function make_cookie_jar(initial: Record<string, string> = {}) {
	const store = new Map<string, string>(Object.entries(initial));
	const deleted: string[] = [];
	const cookies = {
		get: (name: string) => {
			const value = store.get(name);
			return value !== undefined ? { value } : undefined;
		},
		has: (name: string) => store.has(name),
		set: (name: string, value: string) => {
			store.set(name, value);
		},
		delete: (name: string) => {
			deleted.push(name);
			store.delete(name);
		},
		headers: () => [][Symbol.iterator](),
	} as unknown as AstroCookies;
	return { cookies, store, deleted };
}

describe("Astro starter security & cache isolation", () => {
	afterEach(() => {
		storefront_cache.clear();
		clear_refresh_cache();
		vi.unstubAllGlobals();
		delete process.env.COMMERA_TRUST_PROXY;
		delete process.env.COMMERA_TRUST_PROXY_HOPS;
		delete process.env.COMMERA_OAUTH_CLIENT_ID;
		delete process.env.COMMERA_OAUTH_CLIENT_SECRET;
		delete process.env.COMMERA_SESSION_SECRET;
	});

	it("blocks open redirect payloads in sanitize_return_to", () => {
		const origin = "https://shop.example.com";
		expect(sanitize_return_to("/\\evil.com", origin)).toBe("/account");
		expect(sanitize_return_to("//evil.com", origin)).toBe("/account");
		expect(sanitize_return_to("/%09/evil.com", origin)).toBe("/account");
		expect(sanitize_return_to("/%5cevil.com", origin)).toBe("/account");
		expect(sanitize_return_to("https://evil.com/phish", origin)).toBe("/account");
		expect(sanitize_return_to("javascript:alert(1)", origin)).toBe("/account");
		expect(sanitize_return_to("/account?tab=orders#latest", origin)).toBe(
			"/account?tab=orders#latest",
		);
	});

	it("never shares wholesale/authenticated prices with guests and partitions public cache by locale/country", async () => {
		const base = create_commera({ base_url: "https://store.example.com" });
		const { cookies } = make_cookie_jar();

		const wholesale_ctx: ShopperRequestContext = {
			client: base.with_context({ access_token: "b2b-token" }),
			public_client: base,
			is_authenticated: true,
			session_refresh_failed: false,
			locale: "en",
			country: "US",
		};
		const guest_us: ShopperRequestContext = {
			client: base,
			public_client: base,
			is_authenticated: false,
			session_refresh_failed: false,
			locale: "en",
			country: "US",
		};
		const guest_sa: ShopperRequestContext = {
			client: base.with_context({ locale: "ar", country: "SA" }),
			public_client: base.with_context({ locale: "ar", country: "SA" }),
			is_authenticated: false,
			session_refresh_failed: false,
			locale: "ar",
			country: "SA",
		};

		const wholesale_price = await load_catalog_data(
			wholesale_ctx,
			cookies,
			"product:mug",
			["products", "product:mug"],
			async () => ({ price: 50 }),
		);
		expect(wholesale_price).toEqual({ price: 50 });
		expect(storefront_cache.size).toBe(0);

		const retail_us = await load_catalog_data(
			guest_us,
			cookies,
			"product:mug",
			["products", "product:mug"],
			async () => ({ price: 100 }),
		);
		const retail_sa = await load_catalog_data(
			guest_sa,
			cookies,
			"product:mug",
			["products", "product:mug"],
			async () => ({ price: 375 }),
		);

		expect(retail_us).toEqual({ price: 100 });
		expect(retail_sa).toEqual({ price: 375 });
		expect(storefront_cache.size).toBe(2);
	});

	it("blocks spoofed X-Forwarded-For even via Astro clientAddress unless COMMERA_TRUST_PROXY=true", () => {
		const spoofed_req = new Request("https://shop.example.com/", {
			headers: { "X-Forwarded-For": "6.6.6.6, 198.51.100.7" },
		});
		// Astro 5's Node adapter sets clientAddress from X-Forwarded-For; untrusted mode returns null.
		expect(get_buyer_ip(spoofed_req, "6.6.6.6")).toBeNull();

		const direct_req = new Request("https://shop.example.com/");
		expect(get_buyer_ip(direct_req, "203.0.113.5")).toBe("203.0.113.5");
		expect(get_buyer_ip(direct_req)).toBeNull();

		process.env.COMMERA_TRUST_PROXY = "true";
		// Default 1 trusted proxy hop selects the rightmost hop appended by the proxy, not client spoof.
		expect(get_buyer_ip(spoofed_req, "6.6.6.6")).toBe("198.51.100.7");

		process.env.COMMERA_TRUST_PROXY_HOPS = "2";
		expect(get_buyer_ip(spoofed_req, "6.6.6.6")).toBe("6.6.6.6");
	});

	it("rejects blank, malformed, negative, and fractional cart quantities", () => {
		expect(parse_cart_qty("", { allow_zero: true })).toBeNull();
		expect(parse_cart_qty("   ", { allow_zero: true })).toBeNull();
		expect(parse_cart_qty("abc", { allow_zero: true })).toBeNull();
		expect(parse_cart_qty("-1", { allow_zero: true })).toBeNull();
		expect(parse_cart_qty("1.5", { allow_zero: true })).toBeNull();
		expect(parse_cart_qty(null, { allow_zero: true })).toBeNull();
		expect(parse_cart_qty(undefined, { allow_zero: true })).toBeNull();
		expect(parse_cart_qty("0", { allow_zero: false })).toBeNull();
		expect(parse_cart_qty("0", { allow_zero: true })).toBe(0);
		expect(parse_cart_qty(0, { allow_zero: true })).toBe(0);
		expect(parse_cart_qty(" 3 ", { allow_zero: false })).toBe(3);
	});

	it("preserves sessions on transient 429/503 refresh failures and clears only on 400/401", async () => {
		const secret = "test_session_secret_123456";
		process.env.COMMERA_SESSION_SECRET = secret;
		process.env.COMMERA_OAUTH_CLIENT_ID = "cid";
		process.env.COMMERA_OAUTH_CLIENT_SECRET = "csec";

		const expired_cookie = await seal_json(
			{
				access_token: "old_tok",
				refresh_token: "rt_transient",
				token_type: "Bearer",
				expires_at: Date.now() - 60_000,
			},
			secret,
			"session",
		);

		for (const status of [429, 503]) {
			vi.stubGlobal(
				"fetch",
				vi.fn(async () => new Response(JSON.stringify({ error: "busy" }), { status })),
			);
			const jar = make_cookie_jar({ [SESSION_COOKIE]: expired_cookie });
			const res = await resolve_session_access_token(jar.cookies, "https://store.example.com");
			expect(res).toEqual({ access_token: undefined, refresh_failed: true });
			expect(jar.deleted).toEqual([]);
			expect(jar.store.has(SESSION_COOKIE)).toBe(true);
		}

		// A rejected grant (400) clears the session and reports signed-out (not transient failure).
		vi.stubGlobal(
			"fetch",
			vi.fn(async () => new Response(JSON.stringify({ error: "invalid_grant" }), { status: 400 })),
		);
		const invalid_jar = make_cookie_jar({ [SESSION_COOKIE]: expired_cookie });
		const invalid_res = await resolve_session_access_token(
			invalid_jar.cookies,
			"https://store.example.com",
		);
		expect(invalid_res).toEqual({ access_token: undefined, refresh_failed: false });
		expect(invalid_jar.deleted).toEqual([SESSION_COOKIE]);

		// Post-rotation grace window serves a trailing request with the previous refresh token once.
		const fetch_mock = vi.fn(
			async () =>
				new Response(
					JSON.stringify({
						access_token: "new_tok",
						refresh_token: "rt_rotated_2",
						token_type: "Bearer",
						expires_in: 3600,
					}),
					{ status: 200, headers: { "Content-Type": "application/json" } },
				),
		);
		vi.stubGlobal("fetch", fetch_mock);
		const jar_a = make_cookie_jar({ [SESSION_COOKIE]: expired_cookie });
		const jar_b = make_cookie_jar({ [SESSION_COOKIE]: expired_cookie });
		const first = await resolve_session_access_token(jar_a.cookies, "https://store.example.com");
		const second = await resolve_session_access_token(jar_b.cookies, "https://store.example.com");
		expect(first).toEqual({ access_token: "new_tok", refresh_failed: false });
		expect(second).toEqual({ access_token: "new_tok", refresh_failed: false });
		expect(fetch_mock).toHaveBeenCalledTimes(1);
	});

	it("allowlists sort keys and clamps page numbers", () => {
		expect(sanitize_sort("price_low")).toBe("price_low");
		expect(sanitize_sort("evil-cache-flood-123")).toBe("default");
		expect(sanitize_page("999999")).toBe(50);
		expect(sanitize_page("-5")).toBe(1);
	});
});
