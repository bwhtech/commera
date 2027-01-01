import { bytes_to_base64url, random_base64url } from "../encoding.js";
import { CommeraError } from "../errors.js";
import { type FetchLike, normalize_origin_url } from "../transport.js";

export const COMMERA_SIGN_IN_PATH = "/storefront-login";
export const OAUTH_CALLBACK_PATH = "/account/authorize";
export const OAUTH_METHOD_PREFIX = "/api/method/frappe.integrations.oauth2.";
export const DEFAULT_OAUTH_SCOPE = "openid all";

const DEFAULT_EXPIRY_MARGIN_MS = 60_000;

export interface PkcePair {
	code_verifier: string;
	code_challenge: string;
	code_challenge_method: "S256";
	state: string;
}

export interface OAuthClientConfig {
	base_url: string;
	client_id: string;
	client_secret: string;
	fetch?: FetchLike | undefined;
	signal?: AbortSignal | undefined;
}

export interface OAuthTokens {
	access_token: string;
	refresh_token: string;
	token_type: string;
	expires_in: number;
	expires_at: number;
	id_token?: string | undefined;
}

export interface SignInUrlParams {
	public_url: string;
	client_id: string;
	redirect_uri: string;
	code_challenge: string;
	state: string;
	scope?: string | undefined;
	locale?: string | undefined;
	force_login?: boolean | undefined;
}

export interface ExchangeCodeParams extends OAuthClientConfig {
	code: string;
	code_verifier: string;
	redirect_uri: string;
}

export interface RefreshTokensParams extends OAuthClientConfig {
	refresh_token: string;
}

export interface RevokeTokenParams extends OAuthClientConfig {
	token: string;
	token_type_hint?: "refresh_token" | "access_token" | undefined;
}

interface RawOAuthTokenResponse {
	access_token?: string;
	refresh_token?: string;
	token_type?: string;
	expires_in?: number;
	id_token?: string;
	error?: string;
	error_description?: string;
}

export async function create_pkce_pair(): Promise<PkcePair> {
	const code_verifier = random_base64url(32);
	const digest = await globalThis.crypto.subtle.digest(
		"SHA-256",
		new TextEncoder().encode(code_verifier),
	);
	return {
		code_verifier,
		code_challenge: bytes_to_base64url(new Uint8Array(digest)),
		code_challenge_method: "S256",
		state: random_base64url(16),
	};
}

export function get_sign_in_url(params: SignInUrlParams): string {
	const public_url = normalize_origin_url(params.public_url, "public_url");
	const authorize = new URLSearchParams({
		client_id: params.client_id,
		code_challenge: params.code_challenge,
		code_challenge_method: "S256",
		redirect_uri: params.redirect_uri,
		response_type: "code",
		scope: params.scope ?? DEFAULT_OAUTH_SCOPE,
		state: params.state,
	});
	const sign_in = new URL(COMMERA_SIGN_IN_PATH, `${public_url}/`);
	sign_in.searchParams.set("redirect-to", `${OAUTH_METHOD_PREFIX}authorize?${authorize}`);
	if (params.locale) {
		sign_in.searchParams.set("_lang", params.locale);
	}
	if (params.force_login) {
		sign_in.searchParams.set("prompt", "login");
	}
	return sign_in.toString();
}

export async function exchange_code(params: ExchangeCodeParams): Promise<OAuthTokens> {
	return request_tokens(params, {
		grant_type: "authorization_code",
		code: params.code,
		code_verifier: params.code_verifier,
		redirect_uri: params.redirect_uri,
	});
}

/** Rotate the refresh token and return fresh OAuth tokens; the old token stops working. */
export async function refresh_tokens(params: RefreshTokensParams): Promise<OAuthTokens> {
	return request_tokens(params, {
		grant_type: "refresh_token",
		refresh_token: params.refresh_token,
	});
}

/** Revoke a refresh or access token on Commera. Revoking a refresh token revokes its access token. */
export async function revoke_token(params: RevokeTokenParams): Promise<void> {
	const response = await oauth_post(params, "revoke_token", {
		token: params.token,
		token_type_hint: params.token_type_hint ?? "refresh_token",
	});
	if (!response.ok) {
		const payload = await read_oauth_json(response);
		throw new CommeraError(
			payload?.error_description ?? payload?.error ?? (response.statusText || "Token revoke failed."),
			{ status: response.status, exc_type: payload?.error },
		);
	}
}

export function is_token_expired(
	tokens: Pick<OAuthTokens, "expires_at">,
	margin_ms: number = DEFAULT_EXPIRY_MARGIN_MS,
): boolean {
	return !Number.isFinite(tokens.expires_at) || tokens.expires_at - margin_ms <= Date.now();
}

async function request_tokens(
	config: OAuthClientConfig,
	fields: Record<string, string>,
): Promise<OAuthTokens> {
	const response = await oauth_post(config, "get_token", fields);
	const payload = await read_oauth_json(response);
	if (!response.ok || !payload?.access_token || !payload.refresh_token) {
		throw new CommeraError(
			payload?.error_description ?? payload?.error ?? (response.statusText || "OAuth token request failed."),
			{
				status: response.ok ? 502 : response.status,
				exc_type: payload?.error,
			},
		);
	}
	const expires_in = payload.expires_in ?? 0;
	const tokens: OAuthTokens = {
		access_token: payload.access_token,
		refresh_token: payload.refresh_token,
		token_type: payload.token_type ?? "Bearer",
		expires_in,
		expires_at: Date.now() + expires_in * 1000,
	};
	if (payload.id_token !== undefined) {
		tokens.id_token = payload.id_token;
	}
	return tokens;
}

async function oauth_post(
	config: OAuthClientConfig,
	method: string,
	fields: Record<string, string>,
): Promise<Response> {
	const base_url = normalize_origin_url(config.base_url, "base_url");
	const fetch_fn = config.fetch ?? ((input, init) => globalThis.fetch(input, init));
	const url = new URL(`${OAUTH_METHOD_PREFIX}${method}`, `${base_url}/`);
	const body = new URLSearchParams({
		...fields,
		client_id: config.client_id,
		client_secret: config.client_secret,
	});
	try {
		return await fetch_fn(url, {
			method: "POST",
			headers: { Accept: "application/json" },
			body,
			cache: "no-store",
			redirect: "error",
			...(config.signal !== undefined ? { signal: config.signal } : {}),
		});
	} catch (error) {
		throw new CommeraError("Could not reach the store.", { status: 0, cause: error });
	}
}

async function read_oauth_json(response: Response): Promise<RawOAuthTokenResponse | null> {
	try {
		return (await response.json()) as RawOAuthTokenResponse;
	} catch {
		return null;
	}
}
