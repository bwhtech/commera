import { CommeraError } from "./errors.js";

export const STOREFRONT_API_PREFIX = "/api/v2/method/commera.api.storefront.";
export const CART_TOKEN_HEADER = "X-Commera-Cart-Token";
export const IMAGE_RESIZE_PATH = "/api/v2/method/commera.api.storefront.images.get_resized_image";

const METHOD_PATTERN = /^[a-z0-9_]+(\.[a-z0-9_]+)+$/;

const STATUS_MESSAGES: Record<number, string> = {
	401: "Authentication required.",
	403: "Not permitted.",
	404: "Not found.",
	429: "Too many requests.",
};

export type FetchInput = string | URL | Request;
export type FetchLike = (input: FetchInput, init?: RequestInit) => Promise<Response>;
export type HeaderEntries = Headers | Record<string, string> | ReadonlyArray<readonly [string, string]>;

export type QueryParamPrimitive = string | number | boolean;
export type QueryParamValue =
	| QueryParamPrimitive
	| null
	| undefined
	| readonly QueryParamPrimitive[];
export type QueryParams = Record<string, QueryParamValue>;

export interface RequestContext {
	access_token?: string | undefined;
	cart_token?: string | undefined;
	/** Sent as X-Forwarded-For; Frappe trusts it only from private or loopback peers. */
	buyer_ip?: string | null | undefined;
	locale?: string | undefined;
	country?: string | undefined;
	headers?: HeaderEntries | undefined;
	signal?: AbortSignal | undefined;
	/** Extra RequestInit fields, such as Next.js `next` cache options or `cache`. */
	fetch_options?: Record<string, unknown> | undefined;
}

export interface CommeraConfig extends RequestContext {
	base_url: string;
	public_url?: string | undefined;
	fetch?: FetchLike | undefined;
}

export interface RequestOptions extends RequestContext {
	http_method?: "GET" | "POST" | undefined;
	params?: QueryParams | undefined;
	body?: Record<string, unknown> | undefined;
}

export interface ImageUrlOptions {
	width: number;
}

interface FrappeV2Error {
	type?: string;
	message?: string;
	exception?: string;
}

interface FrappeV2Response<T> {
	data?: T;
	errors?: FrappeV2Error[];
	messages?: Array<{ message?: string }>;
}

export function normalize_origin_url(raw_url: string, label: string): string {
	let parsed: URL;
	try {
		parsed = new URL(raw_url);
	} catch {
		throw new TypeError(`${label} must be a valid http:// or https:// URL.`);
	}
	if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
		throw new TypeError(`${label} must use http:// or https://.`);
	}
	if ((parsed.pathname && parsed.pathname !== "/") || parsed.search || parsed.hash) {
		throw new TypeError(`${label} must be an origin URL without a path, query, or fragment.`);
	}
	return parsed.origin;
}

export function resolve_url(base_url: string, path: string): string {
	const trimmed = path.trim();
	if (/^https?:\/\//i.test(trimmed)) {
		return new URL(trimmed).toString();
	}
	if (
		trimmed.startsWith("//") ||
		trimmed.startsWith("/\\") ||
		trimmed.includes("\\") ||
		/^[a-z][a-z0-9+.-]*:/i.test(trimmed)
	) {
		throw new TypeError("Asset and redirect paths must be site-relative or http(s) URLs.");
	}
	const resolved = new URL(trimmed, `${base_url}/`);
	if (resolved.origin !== new URL(base_url).origin) {
		throw new TypeError("Relative paths must resolve within public_url.");
	}
	return resolved.toString();
}

export class CommeraTransport {
	readonly base_url: string;
	readonly public_url: string;
	private readonly fetch_fn: FetchLike;
	private readonly context: RequestContext;

	constructor(config: CommeraConfig) {
		this.base_url = normalize_origin_url(config.base_url, "base_url");
		this.public_url = config.public_url
			? normalize_origin_url(config.public_url, "public_url")
			: this.base_url;
		this.fetch_fn = config.fetch ?? ((input, init) => globalThis.fetch(input, init));
		this.context = extract_context(config);
	}

	with_context(overrides: RequestContext): CommeraTransport {
		return new CommeraTransport({
			base_url: this.base_url,
			public_url: this.public_url,
			fetch: this.fetch_fn,
			...merge_context(this.context, overrides),
		});
	}

	asset_url(path: string): string {
		return resolve_url(this.public_url, path);
	}

	image_url(path: string, options: ImageUrlOptions): string {
		const url = new URL(IMAGE_RESIZE_PATH, `${this.public_url}/`);
		url.searchParams.set("path", path);
		url.searchParams.set("width", String(Math.round(options.width)));
		return url.toString();
	}

	async request<T>(method: string, options: RequestOptions = {}): Promise<T> {
		if (!METHOD_PATTERN.test(method)) {
			throw new TypeError(
				"Method name must be a dotted storefront path such as 'products.get_products'.",
			);
		}

		const ctx = merge_context(this.context, options);
		const http_method = options.http_method ?? (options.body !== undefined ? "POST" : "GET");
		if (http_method === "POST" && options.params && Object.keys(options.params).length > 0) {
			throw new TypeError("Pass POST fields in 'body'; Frappe ignores query params on JSON POST.");
		}

		const localization = build_localization_params(ctx.locale, ctx.country);
		const url = new URL(`${STOREFRONT_API_PREFIX}${method}`, `${this.base_url}/`);
		if (http_method === "GET") {
			append_query_params(url, { ...localization, ...options.params });
		}

		const headers = build_headers(ctx.headers, ctx);
		let body: string | undefined;
		if (http_method === "POST") {
			headers.set("Content-Type", "application/json");
			body = JSON.stringify({ ...localization, ...strip_undefined(options.body ?? {}) });
		}

		const init: RequestInit = {
			...(ctx.fetch_options as RequestInit | undefined),
			method: http_method,
			headers,
			...(body !== undefined ? { body } : {}),
			...(ctx.signal !== undefined ? { signal: ctx.signal } : {}),
		};

		const response = await this.send(url, init);
		const payload = await read_json<FrappeV2Response<T>>(response);

		if (payload === null && response.ok) {
			throw new CommeraError("The store sent an unexpected response.", {
				status: response.status,
			});
		}

		const first_error = payload?.errors?.[0];
		if (!response.ok || first_error) {
			throw new CommeraError(get_error_message(payload ?? {}, response), {
				status: response.status,
				exc_type: first_error?.type,
				retry_after: parse_retry_after(response.headers.get("retry-after")),
			});
		}

		return (payload?.data ?? null) as T;
	}

	async get<T>(method: string, params?: QueryParams, context?: RequestContext): Promise<T> {
		return this.request<T>(method, { ...context, http_method: "GET", params });
	}

	async post<T>(
		method: string,
		body?: Record<string, unknown>,
		context?: RequestContext,
	): Promise<T> {
		return this.request<T>(method, { ...context, http_method: "POST", body });
	}

	private async send(url: URL, init: RequestInit): Promise<Response> {
		try {
			return await this.fetch_fn(url, init);
		} catch (error) {
			throw new CommeraError("Could not reach the store.", {
				status: 0,
				cause: error,
			});
		}
	}
}

function extract_context(source: RequestContext): RequestContext {
	return {
		access_token: source.access_token,
		cart_token: source.cart_token,
		buyer_ip: source.buyer_ip,
		locale: source.locale,
		country: source.country,
		headers: source.headers ? normalize_header_record(source.headers) : undefined,
		signal: source.signal,
		fetch_options: source.fetch_options,
	};
}

function merge_context(base: RequestContext, overrides: RequestContext): RequestContext {
	const merged_fetch_options =
		base.fetch_options || overrides.fetch_options
			? { ...base.fetch_options, ...overrides.fetch_options }
			: undefined;

	const merged_headers = merge_header_entries(base.headers, overrides.headers);

	return {
		access_token: overrides.access_token !== undefined ? overrides.access_token : base.access_token,
		cart_token: overrides.cart_token !== undefined ? overrides.cart_token : base.cart_token,
		buyer_ip: overrides.buyer_ip !== undefined ? overrides.buyer_ip : base.buyer_ip,
		locale: overrides.locale !== undefined ? overrides.locale : base.locale,
		country: overrides.country !== undefined ? overrides.country : base.country,
		headers: merged_headers,
		signal: overrides.signal !== undefined ? overrides.signal : base.signal,
		fetch_options: merged_fetch_options,
	};
}

function normalize_header_record(source: HeaderEntries): Record<string, string> {
	const merged = new Headers();
	apply_headers(merged, source);
	const out: Record<string, string> = {};
	merged.forEach((value, key) => {
		out[key] = value;
	});
	return out;
}

function merge_header_entries(
	base: HeaderEntries | undefined,
	overrides: HeaderEntries | undefined,
): Record<string, string> | undefined {
	if (!base && !overrides) {
		return undefined;
	}
	const merged = new Headers();
	apply_headers(merged, base);
	apply_headers(merged, overrides);
	const out: Record<string, string> = {};
	merged.forEach((value, key) => {
		out[key] = value;
	});
	return out;
}

function build_headers(source: HeaderEntries | undefined, ctx: RequestContext): Headers {
	const headers = new Headers({ Accept: "application/json" });
	apply_headers(headers, source);
	if (ctx.access_token) {
		headers.set("Authorization", `Bearer ${ctx.access_token}`);
	}
	if (ctx.cart_token) {
		headers.set(CART_TOKEN_HEADER, ctx.cart_token);
	}
	if (ctx.buyer_ip) {
		headers.set("X-Forwarded-For", ctx.buyer_ip);
	}
	return headers;
}

function build_localization_params(
	locale: string | undefined,
	country: string | undefined,
): Record<string, string> {
	const params: Record<string, string> = {};
	if (locale) {
		params._lang = locale;
	}
	if (country) {
		params._country = country.toUpperCase();
	}
	return params;
}

function is_readonly_array(value: unknown): value is readonly QueryParamPrimitive[] {
	return Array.isArray(value);
}

function append_query_params(url: URL, params: QueryParams | undefined): void {
	if (!params) {
		return;
	}
	for (const [key, value] of Object.entries(params)) {
		if (value === undefined || value === null) {
			continue;
		}
		if (is_readonly_array(value)) {
			if (value.length > 0) {
				url.searchParams.set(key, value.map(serialize_primitive).join(","));
			}
			continue;
		}
		url.searchParams.set(key, serialize_primitive(value));
	}
}

function serialize_primitive(value: QueryParamPrimitive): string {
	// Frappe parses boolean query params with cint(), where "true" evaluates to 0.
	if (typeof value === "boolean") {
		return value ? "1" : "0";
	}
	return String(value);
}

function strip_undefined(record: Record<string, unknown>): Record<string, unknown> {
	const clean: Record<string, unknown> = {};
	for (const [key, value] of Object.entries(record)) {
		if (value !== undefined) {
			clean[key] = value;
		}
	}
	return clean;
}

function apply_headers(target: Headers, source: HeaderEntries | undefined): void {
	if (!source) {
		return;
	}
	if (source instanceof Headers) {
		source.forEach((value, key) => {
			target.set(key, value);
		});
		return;
	}
	if (Array.isArray(source)) {
		for (const [key, value] of source) {
			target.set(key, value);
		}
		return;
	}
	for (const [key, value] of Object.entries(source)) {
		target.set(key, value);
	}
}

async function read_json<T>(response: Response): Promise<T | null> {
	try {
		return (await response.json()) as T;
	} catch {
		return null;
	}
}

function parse_retry_after(header: string | null): number | undefined {
	if (!header) {
		return undefined;
	}
	const seconds = Number(header);
	if (Number.isFinite(seconds) && seconds >= 0) {
		return seconds;
	}
	const date_ms = Date.parse(header);
	if (!Number.isNaN(date_ms)) {
		return Math.max(0, Math.ceil((date_ms - Date.now()) / 1000));
	}
	return undefined;
}

function get_error_message(payload: FrappeV2Response<unknown>, response: Response): string {
	const error = payload.errors?.[0];
	const raw =
		error?.message ||
		payload.messages?.[0]?.message ||
		error?.exception?.trim().split("\n").pop() ||
		STATUS_MESSAGES[response.status] ||
		response.statusText ||
		"Request failed";
	return strip_html(raw);
}

function strip_html(text: string): string {
	return text.replace(/<\/?[a-z][^>]*>/gi, "").trim();
}
