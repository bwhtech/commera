import { describe, expect, it, vi } from "vitest";

import {
	CART_TOKEN_HEADER,
	CommeraError,
	create_commera,
	is_cart_changed,
	is_checkout_price_changed,
	is_commera_error,
	is_forbidden,
	is_not_found,
	is_rate_limited,
	is_unauthorized,
} from "../src/index.js";

function json_response(
	body: unknown,
	status = 200,
	statusText = "OK",
	extra_headers?: Record<string, string>,
): Response {
	return new Response(JSON.stringify(body), {
		status,
		statusText,
		headers: { "Content-Type": "application/json", ...extra_headers },
	});
}

describe("CommeraTransport & client context", () => {
	it("normalizes base_url and public_url and builds asset and image URLs", () => {
		const commera = create_commera({
			base_url: "http://commera.internal:8000/",
			public_url: "https://shop.example.com/",
		});

		expect(commera.base_url).toBe("http://commera.internal:8000");
		expect(commera.public_url).toBe("https://shop.example.com");
		expect(commera.asset_url("/files/mug.jpg")).toBe("https://shop.example.com/files/mug.jpg");
		expect(commera.asset_url("https://cdn.example.com/mug.jpg")).toBe(
			"https://cdn.example.com/mug.jpg",
		);
		expect(commera.image_url("/files/mug.jpg", { width: 640 })).toBe(
			"https://shop.example.com/api/v2/method/commera.api.storefront.images.get_resized_image?path=%2Ffiles%2Fmug.jpg&width=640",
		);
	});

	it("rejects invalid base_url protocols, paths, method traversal, and unsafe asset URLs", async () => {
		expect(() => create_commera({ base_url: "not-a-url" })).toThrow(TypeError);
		expect(() => create_commera({ base_url: "ftp://shop.example.com" })).toThrow(TypeError);
		expect(() => create_commera({ base_url: "https://shop.example.com/subpath" })).toThrow(TypeError);
		expect(() => create_commera({ base_url: "https://shop.example.com?a=1" })).toThrow(TypeError);

		const commera = create_commera({
			base_url: "https://shop.example.com",
			fetch: async () => json_response({ data: null }),
		});

		await expect(commera.request("../../../frappe.client.get_list")).rejects.toThrow(TypeError);
		await expect(
			commera.request("cart.add_lines", { http_method: "POST", params: { foo: "bar" } }),
		).rejects.toThrow(TypeError);

		expect(() => commera.asset_url("//evil.example/x")).toThrow(TypeError);
		expect(() => commera.asset_url("/\\evil.example/x")).toThrow(TypeError);
		expect(() => commera.asset_url("javascript:alert(1)")).toThrow(TypeError);
	});

	it("isolates per-request context across concurrent SSR shoppers", async () => {
		const calls: Array<{ url: string; headers: Headers; method: string; body?: string }> = [];
		const fetch_fn = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
			calls.push({
				url: String(input),
				headers: new Headers(init?.headers),
				method: init?.method ?? "GET",
				...(typeof init?.body === "string" ? { body: init.body } : {}),
			});
			return json_response({ data: null });
		});

		const base = create_commera({
			base_url: "https://store.example.com",
			locale: "en",
			country: "us",
			fetch: fetch_fn,
		});

		const shopper_a = base.with_context({
			access_token: "token-a",
			buyer_ip: "203.0.113.10",
			locale: "ar",
			country: "sa",
		});
		const shopper_b = base.with_context({
			cart_token: "guest_cart_token_123456789012345678901234",
			buyer_ip: "203.0.113.20",
		});

		await Promise.all([
			shopper_a.cart.get(),
			shopper_b.cart.add_lines([{ item_code: "MUG-1", qty: 2 }]),
			base.shop.get(),
		]);

		expect(calls).toHaveLength(3);

		const a_call = calls.find((c) => c.url.includes("cart.get_cart"));
		expect(a_call?.url).toBe(
			"https://store.example.com/api/v2/method/commera.api.storefront.cart.get_cart?_lang=ar&_country=SA",
		);
		expect(a_call?.headers.get("authorization")).toBe("Bearer token-a");
		expect(a_call?.headers.get(CART_TOKEN_HEADER)).toBeNull();
		expect(a_call?.headers.get("x-forwarded-for")).toBe("203.0.113.10");

		const b_call = calls.find((c) => c.url.includes("cart.add_lines"));
		expect(b_call?.method).toBe("POST");
		expect(b_call?.headers.get("authorization")).toBeNull();
		expect(b_call?.headers.get(CART_TOKEN_HEADER)).toBe(
			"guest_cart_token_123456789012345678901234",
		);
		expect(b_call?.headers.get("x-forwarded-for")).toBe("203.0.113.20");
		expect(JSON.parse(b_call?.body ?? "{}")).toEqual({
			_lang: "en",
			_country: "US",
			lines: [{ item_code: "MUG-1", qty: 2 }],
		});

		const base_call = calls.find((c) => c.url.includes("shop.get_shop"));
		expect(base_call?.headers.get("authorization")).toBeNull();
		expect(base_call?.headers.get(CART_TOKEN_HEADER)).toBeNull();
		expect(base_call?.headers.get("x-forwarded-for")).toBeNull();
	});

	it("merges headers across base client, with_context, and per-call options", async () => {
		let captured_init: RequestInit | undefined;
		const base = create_commera({
			base_url: "https://store.example.com",
			headers: { "CF-Access-Client-Id": "cf-id", "X-Storefront": "base" },
			fetch_options: { cache: "force-cache" },
			fetch: async (_input, init) => {
				captured_init = init;
				return json_response({ data: [] });
			},
		});

		const scoped = base.with_context({
			headers: { "X-Storefront": "astro", "X-Request-Id": "req-1" },
		});

		await scoped.collections.get_list({
			headers: { "X-Trace-Id": "trace-1" },
			fetch_options: { next: { tags: ["collections"] } },
		});

		const headers = new Headers(captured_init?.headers);
		expect(headers.get("cf-access-client-id")).toBe("cf-id");
		expect(headers.get("x-storefront")).toBe("astro");
		expect(headers.get("x-request-id")).toBe("req-1");
		expect(headers.get("x-trace-id")).toBe("trace-1");
		expect((captured_init as Record<string, unknown>)?.cache).toBe("force-cache");
		expect((captured_init as Record<string, unknown>)?.next).toEqual({ tags: ["collections"] });
	});

	it("serializes boolean query params as 1/0 for Frappe cint compatibility", async () => {
		let captured_url = "";
		const commera = create_commera({
			base_url: "https://store.example.com",
			fetch: async (input) => {
				captured_url = String(input);
				return json_response({ data: null });
			},
		});

		await commera.request("custom.check", { params: { active: true, archived: false } });
		const parsed = new URL(captured_url);
		expect(parsed.searchParams.get("active")).toBe("1");
		expect(parsed.searchParams.get("archived")).toBe("0");
	});

	it("parses Frappe v2 errors, strips HTML tags without eating math, and reads Retry-After", async () => {
		const commera = create_commera({
			base_url: "https://store.example.com",
			fetch: async () =>
				json_response(
					{
						errors: [
							{
								type: "CartChangedError",
								message: "<b>Qty must satisfy 1 < qty and qty < 10.</b>",
							},
						],
					},
					429,
					"Too Many Requests",
					{ "Retry-After": "45" },
				),
		});

		let caught: unknown;
		try {
			await commera.cart.set_lines([], 1);
		} catch (error) {
			caught = error;
		}

		expect(is_commera_error(caught)).toBe(true);
		expect(is_cart_changed(caught)).toBe(true);
		expect(is_rate_limited(caught)).toBe(true);
		expect(caught).toBeInstanceOf(CommeraError);
		expect((caught as CommeraError).message).toBe("Qty must satisfy 1 < qty and qty < 10.");
		expect((caught as CommeraError).retry_after).toBe(45);
	});

	it("wraps network failures as status 0 CommeraError", async () => {
		const commera = create_commera({
			base_url: "https://store.example.com",
			fetch: async () => {
				throw new TypeError("fetch failed");
			},
		});

		await expect(commera.shop.get()).rejects.toMatchObject({
			name: "CommeraError",
			status: 0,
			message: "Could not reach the store.",
		});
	});

	it("supports all typed error guards", () => {
		expect(is_not_found(new CommeraError("Missing", { status: 404 }))).toBe(true);
		expect(
			is_not_found(new CommeraError("Missing", { status: 417, exc_type: "DoesNotExistError" })),
		).toBe(true);
		expect(is_unauthorized(new CommeraError("Denied", { status: 401 }))).toBe(true);
		expect(is_forbidden(new CommeraError("Denied", { status: 403 }))).toBe(true);
		expect(
			is_forbidden(new CommeraError("Denied", { status: 403, exc_type: "PermissionError" })),
		).toBe(true);
		expect(is_rate_limited(new CommeraError("Slow down", { status: 429 }))).toBe(true);
		expect(
			is_checkout_price_changed(
				new CommeraError("Changed", { status: 417, exc_type: "CheckoutPriceChangedError" }),
			),
		).toBe(true);
	});
});
