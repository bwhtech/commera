import { is_commera_error } from "@commera/sdk";
import { is_token_expired, type OAuthTokens, refresh_tokens } from "@commera/sdk/oauth";
import type { AstroCookies } from "astro";

import { read_env } from "./env.js";

export const SESSION_COOKIE = "commera_session";
export const OAUTH_STATE_COOKIE = "commera_oauth_state";
const SESSION_MAX_AGE = 7 * 24 * 60 * 60;
const OAUTH_STATE_MAX_AGE = 10 * 60;
const MIN_SECRET_LENGTH = 16;

// Deduplicate concurrent refreshes and absorb brief post-rotation races in one Node process.
const inflight_refreshes = new Map<string, Promise<OAuthTokens>>();
const recent_refreshes = new Map<string, { tokens: OAuthTokens; expires_at: number }>();
const REFRESH_GRACE_MS = 15_000;

export interface SessionAccessResult {
	access_token: string | undefined;
	refresh_failed: boolean;
}

export interface OAuthPendingState {
	code_verifier: string;
	state: string;
	return_to: string;
}

function get_session_secret(): string | undefined {
	const secret = read_env("COMMERA_SESSION_SECRET");
	if (!secret || secret.length < MIN_SECRET_LENGTH) {
		return undefined;
	}
	return secret;
}

async function derive_aes_key(secret: string, purpose: string): Promise<CryptoKey> {
	const material = new TextEncoder().encode(`commera-astro:${purpose}:${secret}`);
	const digest = await globalThis.crypto.subtle.digest("SHA-256", material);
	return globalThis.crypto.subtle.importKey("raw", digest, { name: "AES-GCM" }, false, [
		"encrypt",
		"decrypt",
	]);
}

function to_base64url(bytes: Uint8Array): string {
	return Buffer.from(bytes).toString("base64url");
}

function from_base64url(value: string): Uint8Array | null {
	try {
		return new Uint8Array(Buffer.from(value, "base64url"));
	} catch {
		return null;
	}
}

export async function seal_json(payload: unknown, secret: string, purpose: string): Promise<string> {
	const iv = globalThis.crypto.getRandomValues(new Uint8Array(12));
	const key = await derive_aes_key(secret, purpose);
	const plaintext = new TextEncoder().encode(JSON.stringify(payload));
	const encrypted = new Uint8Array(
		await globalThis.crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, plaintext),
	);
	return `${to_base64url(iv)}.${to_base64url(encrypted)}`;
}

export async function unseal_json<T>(
	token: string | undefined,
	secret: string,
	purpose: string,
): Promise<T | null> {
	if (!token) {
		return null;
	}
	const [iv_part, body_part] = token.split(".");
	if (!iv_part || !body_part) {
		return null;
	}
	const iv = from_base64url(iv_part);
	const ciphertext = from_base64url(body_part);
	if (!iv || !ciphertext) {
		return null;
	}
	try {
		const key = await derive_aes_key(secret, purpose);
		const decrypted = await globalThis.crypto.subtle.decrypt(
			{ name: "AES-GCM", iv: iv as BufferSource },
			key,
			ciphertext as BufferSource,
		);
		return JSON.parse(new TextDecoder().decode(decrypted)) as T;
	} catch {
		return null;
	}
}

export function sanitize_return_to(
	raw: string | null | undefined,
	trusted_origin: string,
	fallback = "/account",
): string {
	if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.includes("\\")) {
		return fallback;
	}
	if (/[\x00-\x1f\x7f]/.test(raw)) {
		return fallback;
	}
	let decoded: string;
	try {
		decoded = decodeURIComponent(raw);
	} catch {
		return fallback;
	}
	if (/[\x00-\x1f\x7f\\]/.test(decoded) || decoded.startsWith("//")) {
		return fallback;
	}
	try {
		const base = new URL(trusted_origin);
		const resolved = new URL(raw, base);
		if (resolved.origin !== base.origin || !resolved.pathname.startsWith("/")) {
			return fallback;
		}
		return `${resolved.pathname}${resolved.search}${resolved.hash}`;
	} catch {
		return fallback;
	}
}

export function cookie_options(max_age: number, request?: Request) {
	const is_https =
		process.env.NODE_ENV === "production" ||
		(request ? new URL(request.url).protocol === "https:" : false) ||
		request?.headers.get("x-forwarded-proto") === "https";
	return {
		httpOnly: true,
		path: "/",
		sameSite: "lax" as const,
		secure: is_https,
		maxAge: max_age,
	};
}

export function is_oauth_configured(): boolean {
	return Boolean(
		read_env("COMMERA_OAUTH_CLIENT_ID") &&
			read_env("COMMERA_OAUTH_CLIENT_SECRET") &&
			get_session_secret(),
	);
}

export async function write_oauth_state(
	cookies: AstroCookies,
	state: OAuthPendingState,
	request?: Request,
): Promise<void> {
	const secret = get_session_secret();
	if (!secret) {
		throw new Error("COMMERA_SESSION_SECRET (at least 16 characters) is required for OAuth.");
	}
	cookies.set(
		OAUTH_STATE_COOKIE,
		await seal_json(state, secret, "oauth-state"),
		cookie_options(OAUTH_STATE_MAX_AGE, request),
	);
}

export async function consume_oauth_state(cookies: AstroCookies): Promise<OAuthPendingState | null> {
	const secret = get_session_secret();
	const raw = cookies.get(OAUTH_STATE_COOKIE)?.value;
	cookies.delete(OAUTH_STATE_COOKIE, { path: "/" });
	if (!secret) {
		return null;
	}
	return unseal_json<OAuthPendingState>(raw, secret, "oauth-state");
}

export async function write_session(
	cookies: AstroCookies,
	tokens: OAuthTokens,
	request?: Request,
): Promise<void> {
	const secret = get_session_secret();
	if (!secret) {
		throw new Error("COMMERA_SESSION_SECRET (at least 16 characters) is required for OAuth.");
	}
	cookies.set(
		SESSION_COOKIE,
		await seal_json(tokens, secret, "session"),
		cookie_options(SESSION_MAX_AGE, request),
	);
}

export async function read_session(cookies: AstroCookies): Promise<OAuthTokens | null> {
	const secret = get_session_secret();
	if (!secret) {
		return null;
	}
	return unseal_json<OAuthTokens>(cookies.get(SESSION_COOKIE)?.value, secret, "session");
}

export function clear_session(cookies: AstroCookies): void {
	cookies.delete(SESSION_COOKIE, { path: "/" });
}

export function clear_refresh_cache(): void {
	inflight_refreshes.clear();
	recent_refreshes.clear();
}

function store_recent_refresh(old_refresh_token: string, tokens: OAuthTokens): void {
	const now = Date.now();
	if (recent_refreshes.size > 100) {
		for (const [key, entry] of recent_refreshes) {
			if (entry.expires_at <= now) {
				recent_refreshes.delete(key);
			}
		}
	}
	recent_refreshes.set(old_refresh_token, { tokens, expires_at: now + REFRESH_GRACE_MS });
}

export async function resolve_session_access_token(
	cookies: AstroCookies,
	base_url: string,
	request?: Request,
): Promise<SessionAccessResult> {
	const session = await read_session(cookies);
	if (!session) {
		return { access_token: undefined, refresh_failed: false };
	}
	if (!is_token_expired(session)) {
		return { access_token: session.access_token, refresh_failed: false };
	}
	const client_id = read_env("COMMERA_OAUTH_CLIENT_ID");
	const client_secret = read_env("COMMERA_OAUTH_CLIENT_SECRET");
	if (!client_id || !client_secret) {
		return { access_token: undefined, refresh_failed: false };
	}

	const recent = recent_refreshes.get(session.refresh_token);
	if (recent && recent.expires_at > Date.now()) {
		await write_session(cookies, recent.tokens, request);
		return { access_token: recent.tokens.access_token, refresh_failed: false };
	}

	let pending = inflight_refreshes.get(session.refresh_token);
	if (!pending) {
		pending = refresh_tokens({
			base_url,
			client_id,
			client_secret,
			refresh_token: session.refresh_token,
		}).finally(() => {
			inflight_refreshes.delete(session.refresh_token);
		});
		inflight_refreshes.set(session.refresh_token, pending);
	}

	try {
		const refreshed = await pending;
		store_recent_refresh(session.refresh_token, refreshed);
		await write_session(cookies, refreshed, request);
		return { access_token: refreshed.access_token, refresh_failed: false };
	} catch (error) {
		// Drop the session only on rejected OAuth grants; preserve it on transient 429/5xx outages.
		if (is_commera_error(error) && (error.status === 400 || error.status === 401)) {
			clear_session(cookies);
			return { access_token: undefined, refresh_failed: false };
		}
		return { access_token: undefined, refresh_failed: true };
	}
}

export async function get_valid_access_token(
	cookies: AstroCookies,
	base_url: string,
	request?: Request,
): Promise<string | undefined> {
	const result = await resolve_session_access_token(cookies, base_url, request);
	return result.access_token;
}
