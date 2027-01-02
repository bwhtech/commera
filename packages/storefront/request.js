import { get_request_params } from './localization.js';
import { t } from './translate.js';

const API_ROOT = '/api/v2/method/commera.api.storefront';
const DEFAULT_TIMEOUT_MS = 15000;
const HTML_ENTITIES = {
	'&amp;': '&',
	'&lt;': '<',
	'&gt;': '>',
	'&quot;': '"',
	'&#39;': "'",
	'&apos;': "'",
	'&nbsp;': ' ',
};
// Functions so the string extraction sees each message inside t().
const STATUS_MESSAGES = {
	401: () => t('Your session expired. Please sign in again.'),
	403: () => t('Not permitted.'),
	404: () => t('Not found.'),
	409: () => t('This changed elsewhere. Refresh and try again.'),
	422: () => t('Please check the details you entered and try again.'),
	429: () => t('Too many attempts. Please wait a moment and try again.'),
	500: () =>
		t('The store is temporarily unavailable. Please try again in a moment.'),
	502: () =>
		t('The store is temporarily unavailable. Please try again in a moment.'),
	503: () =>
		t('The store is temporarily unavailable. Please try again in a moment.'),
	504: () =>
		t('The store took too long to respond. Please try again in a moment.'),
};

export class StorefrontError extends Error {
	constructor(
		message,
		{
			status,
			exc_type,
			cause,
			retry_after = null,
			raw_exception = null,
			is_offline = false,
			is_timeout = false,
		} = {},
	) {
		super(message, { cause });
		this.name = 'StorefrontError';
		this.status = status;
		this.exc_type = exc_type;
		this.retry_after = retry_after;
		this.raw_exception = raw_exception;
		this.is_offline = is_offline;
		this.is_timeout = is_timeout;
	}
}

export async function get(method, params = {}) {
	const query = new URLSearchParams();
	for (const [key, value] of Object.entries(with_localization(params))) {
		if (value !== undefined && value !== null) {
			query.set(key, typeof value === 'object' ? JSON.stringify(value) : value);
		}
	}
	const search = query.size ? `?${query}` : '';
	return request(`${API_ROOT}.${method}${search}`, { method: 'GET' });
}

export async function post(method, params = {}) {
	return request(`${API_ROOT}.${method}`, {
		method: 'POST',
		headers: {
			'Content-Type': 'application/json',
			'X-Frappe-CSRF-Token': get_csrf_token(),
		},
		body: JSON.stringify(with_localization(params)),
	});
}

// The server resolves `_lang` and `_country` as the page URL did, so replies match the page.
function with_localization(params) {
	return { ...params, ...get_request_params() };
}

function get_csrf_token() {
	return (
		globalThis.commera_storefront_config?.csrf_token ??
		globalThis.frappe?.csrf_token ??
		''
	);
}

async function request(url, { headers = {}, ...options }) {
	const response = await send(url, {
		...options,
		credentials: 'same-origin',
		headers: { Accept: 'application/json', ...headers },
	});
	const body = await read_json(response);
	if (body === null && response.ok) {
		throw new StorefrontError(t('The store sent an unexpected response.'), {
			status: response.status,
		});
	}
	const error = body?.errors?.[0];
	if (!response.ok || error) {
		const retry_after = parse_retry_after(response);
		throw new StorefrontError(
			get_error_message(body ?? {}, response, retry_after),
			{
				status: response.status,
				exc_type: error?.type,
				retry_after,
				raw_exception: error?.exception?.trim() || null,
			},
		);
	}
	return body.data ?? null;
}

async function send(url, options) {
	const signal =
		options.signal ??
		(typeof AbortSignal !== 'undefined' &&
		typeof AbortSignal.timeout === 'function'
			? AbortSignal.timeout(DEFAULT_TIMEOUT_MS)
			: undefined);
	try {
		return await fetch(url, signal ? { ...options, signal } : options);
	} catch (error) {
		const is_timeout = error?.name === 'TimeoutError';
		const is_offline =
			typeof navigator !== 'undefined' && navigator.onLine === false;
		const message = is_timeout
			? t('The store took too long to respond. Please try again.')
			: is_offline
			  ? t('You appear to be offline. Check your connection and try again.')
			  : t('Could not reach the store.');
		throw new StorefrontError(message, {
			status: 0,
			cause: error,
			is_offline,
			is_timeout,
		});
	}
}

async function read_json(response) {
	try {
		return await response.json();
	} catch {
		return null;
	}
}

function parse_retry_after(response) {
	const header = response?.headers?.get?.('Retry-After');
	if (!header) return null;
	const seconds = Number(header);
	return Number.isFinite(seconds) && seconds > 0 ? Math.ceil(seconds) : null;
}

function read_server_messages(raw) {
	if (!raw) return '';
	try {
		const list = typeof raw === 'string' ? JSON.parse(raw) : raw;
		if (!Array.isArray(list)) return '';
		for (const item of list) {
			const parsed = typeof item === 'string' ? JSON.parse(item) : item;
			if (parsed?.message) return parsed.message;
		}
	} catch {
		return '';
	}
	return '';
}

function get_error_message(body, response, retry_after = null) {
	const error = body.errors?.[0] ?? {};
	const server_message =
		error.message ||
		body.messages?.[0]?.message ||
		read_server_messages(body._server_messages);
	if (server_message) return strip_html(server_message);
	if (response.status === 429 && retry_after) {
		return t('Too many attempts. Please wait {0} seconds and try again.', [
			retry_after,
		]);
	}
	return strip_html(
		STATUS_MESSAGES[response.status]?.() || t('Request failed'),
	);
}

function strip_html(text) {
	return String(text)
		.replace(/<br\s*\/?>/gi, '\n')
		.replace(/<[^>]*>/g, '')
		.replace(
			/&(amp|lt|gt|quot|#39|apos|nbsp);/g,
			(entity) => HTML_ENTITIES[entity] ?? entity,
		)
		.trim();
}
