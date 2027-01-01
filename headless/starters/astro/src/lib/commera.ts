import {
	type CommeraClient,
	create_commera,
	generate_cart_token,
	is_unauthorized,
	type RequestContext,
	type ShopDetails,
} from "@commera/sdk";
import type { AstroCookies } from "astro";

import { storefront_cache } from "./cache.js";
import { read_env } from "./env.js";
import { clear_session, cookie_options, resolve_session_access_token } from "./session.js";

export const CART_COOKIE = "commera_cart_token";
const CART_COOKIE_MAX_AGE = 30 * 24 * 60 * 60;
const ALLOWED_SORTS = new Set([
	"default",
	"new_arrival",
	"price_low",
	"price_high",
	"name",
	"discount",
]);

export interface ShopperRequestContext {
	client: CommeraClient;
	public_client: CommeraClient;
	is_authenticated: boolean;
	session_refresh_failed: boolean;
	locale: string;
	country: string;
}

export function get_commera_base_url(): string {
	return read_env("COMMERA_URL") || "http://commera.localhost:8000";
}

export function get_commera_public_url(): string {
	return read_env("COMMERA_PUBLIC_URL") || get_commera_base_url();
}

export function get_site_url(request?: Request): string {
	const configured = read_env("COMMERA_SITE_URL");
	if (configured) {
		return configured.replace(/\/+$/, "");
	}
	if (request) {
		return new URL(request.url).origin;
	}
	return "http://127.0.0.1:4321";
}

export function get_base_client(): CommeraClient {
	return create_commera({
		base_url: get_commera_base_url(),
		public_url: get_commera_public_url(),
	});
}

export function get_buyer_ip(request: Request, client_address?: string): string | null {
	if (read_env("COMMERA_TRUST_PROXY") === "true") {
		const forwarded = request.headers.get("x-forwarded-for");
		if (forwarded) {
			const hops = Math.max(1, Number.parseInt(read_env("COMMERA_TRUST_PROXY_HOPS") ?? "1", 10) || 1);
			const entries = forwarded
				.split(",")
				.map((part) => part.trim())
				.filter(Boolean);
			if (entries.length > 0) {
				// Pick from the right so a client-spoofed leftmost entry cannot override the trusted proxy hop.
				return entries[Math.max(0, entries.length - hops)] ?? null;
			}
		}
		const real_ip = request.headers.get("x-real-ip")?.trim();
		if (real_ip) {
			return real_ip;
		}
		return client_address?.trim() || null;
	}
	// Astro's Node adapter derives clientAddress from X-Forwarded-For when present; ignore both if untrusted.
	if (request.headers.has("x-forwarded-for")) {
		return null;
	}
	return client_address?.trim() || null;
}

export async function load_shop_info(): Promise<ShopDetails> {
	const commera = get_base_client();
	const { value } = await storefront_cache.get_or_load("shop:default", ["shop"], () =>
		commera.shop.get(),
	);
	return value;
}

export function parse_cart_qty(raw: unknown, options: { allow_zero: boolean }): number | null {
	const min = options.allow_zero ? 0 : 1;
	if (typeof raw === "number") {
		return Number.isSafeInteger(raw) && raw >= min ? raw : null;
	}
	if (typeof raw === "string") {
		const trimmed = raw.trim();
		if (!/^\d+$/.test(trimmed)) {
			return null;
		}
		const parsed = Number.parseInt(trimmed, 10);
		return Number.isSafeInteger(parsed) && parsed >= min ? parsed : null;
	}
	return null;
}

export function sanitize_sort(raw: string | null | undefined): string {
	return raw && ALLOWED_SORTS.has(raw) ? raw : "default";
}

export function sanitize_page(raw: string | null | undefined): number {
	const parsed = Number.parseInt(raw ?? "1", 10);
	if (!Number.isFinite(parsed) || parsed < 1) {
		return 1;
	}
	return Math.min(parsed, 50);
}

export function ensure_cart_token(cookies: AstroCookies, request?: Request): string {
	const existing = cookies.get(CART_COOKIE)?.value;
	if (existing && /^[A-Za-z0-9_-]{32,128}$/.test(existing)) {
		return existing;
	}
	const token = generate_cart_token();
	cookies.set(CART_COOKIE, token, cookie_options(CART_COOKIE_MAX_AGE, request));
	return token;
}

export async function get_shopper_context(
	cookies: AstroCookies,
	request: Request,
	options: {
		create_cart_token?: boolean;
		locale?: string;
		country?: string;
		client_address?: string;
	} = {},
): Promise<ShopperRequestContext> {
	const base = get_base_client();
	const locale = options.locale ?? "";
	const country = (options.country ?? "").toUpperCase();
	const { access_token, refresh_failed } = await resolve_session_access_token(
		cookies,
		base.base_url,
		request,
	);
	const raw_cart_token = cookies.get(CART_COOKIE)?.value;
	// Never mint or attach a guest cart token when a signed-in shopper's refresh temporarily failed.
	const cart_token = refresh_failed
		? undefined
		: options.create_cart_token
			? ensure_cart_token(cookies, request)
			: raw_cart_token && /^[A-Za-z0-9_-]{32,128}$/.test(raw_cart_token)
				? raw_cart_token
				: undefined;

	const public_client = base.with_context({
		locale: locale || undefined,
		country: country || undefined,
	});
	const context: RequestContext = {
		access_token,
		cart_token,
		buyer_ip: get_buyer_ip(request, options.client_address),
		locale: locale || undefined,
		country: country || undefined,
	};
	return {
		client: base.with_context(context),
		public_client,
		is_authenticated: Boolean(access_token),
		session_refresh_failed: refresh_failed,
		locale: locale || "default",
		country: country || "default",
	};
}

export async function get_shopper_client(
	cookies: AstroCookies,
	request: Request,
	options: {
		create_cart_token?: boolean;
		locale?: string;
		country?: string;
		client_address?: string;
	} = {},
): Promise<CommeraClient> {
	const ctx = await get_shopper_context(cookies, request, options);
	return ctx.client;
}

/** Bypass shared cache for signed-in shoppers so wholesale prices never leak to guests. */
export async function load_catalog_data<T>(
	ctx: ShopperRequestContext,
	cookies: AstroCookies,
	key: string,
	tags: readonly string[],
	loader: (client: CommeraClient) => Promise<T>,
): Promise<T> {
	if (ctx.is_authenticated) {
		try {
			return await loader(ctx.client);
		} catch (error) {
			if (is_unauthorized(error)) {
				clear_session(cookies);
				return load_public_cached(ctx, key, tags, loader);
			}
			throw error;
		}
	}
	return load_public_cached(ctx, key, tags, loader);
}

async function load_public_cached<T>(
	ctx: ShopperRequestContext,
	key: string,
	tags: readonly string[],
	loader: (client: CommeraClient) => Promise<T>,
): Promise<T> {
	const scoped_key = `${ctx.locale}:${ctx.country}:${key}`;
	const { value } = await storefront_cache.get_or_load(scoped_key, tags, () =>
		loader(ctx.public_client),
	);
	return value;
}

export async function safe_get_cart(ctx: ShopperRequestContext, cookies: AstroCookies) {
	if (ctx.session_refresh_failed) {
		return null;
	}
	try {
		return await ctx.client.cart.get();
	} catch (error) {
		if (is_unauthorized(error)) {
			clear_session(cookies);
		}
		return null;
	}
}

export function format_money(amount: number | null, currency: string, locale = "en"): string {
	if (amount === null) {
		return "Unavailable";
	}
	try {
		return new Intl.NumberFormat(locale, {
			style: "currency",
			currency,
			maximumFractionDigits: 2,
		}).format(amount);
	} catch {
		return `${currency} ${amount.toFixed(2)}`;
	}
}
