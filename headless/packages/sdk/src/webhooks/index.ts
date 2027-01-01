import { base64_to_bytes, bytes_to_base64 } from "../encoding.js";

export const WEBHOOK_SIGNATURE_HEADER = "x-commera-hmac-sha256";
export const WEBHOOK_EVENT_HEADER = "x-commera-event";
export const WEBHOOK_EVENT_ID_HEADER = "x-commera-event-id";
export const TEST_WEBHOOK_EVENT = "webhook_test";

export const WEBHOOK_EVENTS = [
	"order_placed",
	"order_paid",
	"order_fulfilled",
	"order_shipment_dispatched",
	"order_delivered",
	"order_cancelled",
	"order_refunded",
	"order_returned",
	"order_updated",
	"product_updated",
	"inventory_changed",
	"collection_updated",
	"page_updated",
	"menu_updated",
	"gift_card_issued",
	"gift_card_updated",
	"gift_card_redeemed",
	"gift_card_credited",
	"gift_card_debited",
	"gift_card_disabled",
	"gift_card_expired",
] as const;

const KNOWN_EVENT_SET: ReadonlySet<string> = new Set<string>([
	...WEBHOOK_EVENTS,
	TEST_WEBHOOK_EVENT,
]);

export type WebhookEventName = (typeof WEBHOOK_EVENTS)[number] | typeof TEST_WEBHOOK_EVENT;
export type WebhookBodyInput = string | Uint8Array | ArrayBuffer;

export type WebhookVerificationErrorCode =
	| "missing_signature"
	| "invalid_signature"
	| "invalid_encoding"
	| "invalid_json"
	| "invalid_payload"
	| "event_mismatch";

export class WebhookVerificationError extends Error {
	readonly code: WebhookVerificationErrorCode;
	readonly status: 400 | 401;

	constructor(message: string, code: WebhookVerificationErrorCode, status: 400 | 401) {
		super(message);
		this.name = "WebhookVerificationError";
		this.code = code;
		this.status = status;
	}
}

export interface WebhookEnvelope<TEvent extends string, TData> {
	id: string;
	event: TEvent;
	reference_doctype: string | null;
	reference_name: string | null;
	created_at: string;
	data: TData;
}

export interface ProductUpdatedData {
	item_code: string;
	changed: string[];
	handles: string[];
}

export interface InventoryChangedData {
	warehouse: string;
	actual_qty: number;
	available_qty: number;
	handles: string[];
}

export interface CollectionUpdatedData {
	handle: string;
}

export interface PageUpdatedData {
	route?: string | null;
}

export type MenuUpdatedData = Record<string, unknown>;

export interface OrderShipmentDispatchedData {
	shipment: string;
	carrier: string | null;
	awb: string | null;
	tracking_url: string | null;
	line_items?: Array<Record<string, unknown>>;
}

export interface OrderRefundedData {
	payment_entry: string;
	amount: number;
}

export interface OrderReturnedData {
	status: string;
	partial: boolean;
	delivery_note?: string | undefined;
}

export interface OrderUpdatedData {
	status: string | null;
}

export interface GiftCardWebhookData {
	gift_card: string;
	masked_code: string;
	last_characters: string;
	status: string;
	source: string;
	initial_value: number;
	balance: number;
	currency: string;
	customer: string | null;
	sales_order: string | null;
	expires_on: string | null;
	recipient_email: string | null;
	amount?: number;
	balance_after?: number;
	transaction?: string;
	reason?: string | null;
	note?: string | null;
}

export type KnownCommeraWebhookEvent =
	| WebhookEnvelope<"product_updated", ProductUpdatedData>
	| WebhookEnvelope<"inventory_changed", InventoryChangedData>
	| WebhookEnvelope<"collection_updated", CollectionUpdatedData>
	| WebhookEnvelope<"page_updated", PageUpdatedData>
	| WebhookEnvelope<"menu_updated", MenuUpdatedData>
	| WebhookEnvelope<"order_placed", Record<string, unknown>>
	| WebhookEnvelope<"order_paid", Record<string, unknown>>
	| WebhookEnvelope<"order_fulfilled", Record<string, unknown>>
	| WebhookEnvelope<"order_shipment_dispatched", OrderShipmentDispatchedData>
	| WebhookEnvelope<"order_delivered", Record<string, unknown>>
	| WebhookEnvelope<"order_cancelled", Record<string, unknown>>
	| WebhookEnvelope<"order_refunded", OrderRefundedData>
	| WebhookEnvelope<"order_returned", OrderReturnedData>
	| WebhookEnvelope<"order_updated", OrderUpdatedData>
	| WebhookEnvelope<"gift_card_issued", GiftCardWebhookData>
	| WebhookEnvelope<"gift_card_updated", GiftCardWebhookData>
	| WebhookEnvelope<"gift_card_redeemed", GiftCardWebhookData>
	| WebhookEnvelope<"gift_card_credited", GiftCardWebhookData>
	| WebhookEnvelope<"gift_card_debited", GiftCardWebhookData>
	| WebhookEnvelope<"gift_card_disabled", GiftCardWebhookData>
	| WebhookEnvelope<"gift_card_expired", GiftCardWebhookData>
	| WebhookEnvelope<"webhook_test", { test: boolean }>;

export type UnknownCommeraWebhookEvent = WebhookEnvelope<string & {}, Record<string, unknown>>;
export type CommeraWebhookEvent = KnownCommeraWebhookEvent | UnknownCommeraWebhookEvent;

export interface VerifyWebhookSignatureInput {
	secret: string;
	body: WebhookBodyInput;
	signature: string | null | undefined;
}

export interface ParseWebhookPayloadOptions {
	header_event?: string | null | undefined;
	header_event_id?: string | null | undefined;
}

export interface ParseWebhookRequestOptions {
	secret: string;
}

export interface InvalidationTargets {
	products: string[];
	collections: string[];
	pages: string[];
	shop: boolean;
	products_index: boolean;
	collections_index: boolean;
	all_products: boolean;
	all_collections: boolean;
	all_pages: boolean;
}

export function is_known_webhook_event(
	event: CommeraWebhookEvent,
): event is KnownCommeraWebhookEvent {
	return KNOWN_EVENT_SET.has(event.event);
}

export async function sign_webhook_body(secret: string, body: WebhookBodyInput): Promise<string> {
	const key = await import_hmac_key(secret, ["sign"]);
	const bytes = to_body_bytes(body);
	const signature = await globalThis.crypto.subtle.sign("HMAC", key, to_buffer_source(bytes));
	return bytes_to_base64(new Uint8Array(signature));
}

export async function verify_webhook_signature(
	input: VerifyWebhookSignatureInput,
): Promise<boolean> {
	if (!input.secret || !input.signature) {
		return false;
	}
	const received = base64_to_bytes(input.signature);
	if (!received) {
		return false;
	}
	const key = await import_hmac_key(input.secret, ["verify"]);
	const bytes = to_body_bytes(input.body);
	return globalThis.crypto.subtle.verify(
		"HMAC",
		key,
		to_buffer_source(received),
		to_buffer_source(bytes),
	);
}

export function parse_webhook_payload(
	body: string,
	options: ParseWebhookPayloadOptions = {},
): CommeraWebhookEvent {
	let parsed: unknown;
	try {
		parsed = JSON.parse(body);
	} catch {
		throw new WebhookVerificationError("Webhook body is not valid JSON.", "invalid_json", 400);
	}

	if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
		throw new WebhookVerificationError(
			"Webhook body must be a JSON object.",
			"invalid_payload",
			400,
		);
	}

	const record = parsed as Record<string, unknown>;
	if (typeof record.event !== "string" || record.event.length === 0) {
		throw new WebhookVerificationError(
			"Webhook payload is missing an event name.",
			"invalid_payload",
			400,
		);
	}

	if (options.header_event && options.header_event !== record.event) {
		throw new WebhookVerificationError(
			"Webhook event header does not match payload.",
			"event_mismatch",
			400,
		);
	}

	if (
		record.data !== undefined &&
		(typeof record.data !== "object" || record.data === null || Array.isArray(record.data))
	) {
		throw new WebhookVerificationError(
			"Webhook payload data must be a JSON object.",
			"invalid_payload",
			400,
		);
	}

	const id =
		typeof record.id === "string" && record.id.length > 0
			? record.id
			: (options.header_event_id ?? "");

	const data = (record.data as Record<string, unknown> | undefined) ?? {};

	return {
		id,
		event: record.event,
		reference_doctype: typeof record.reference_doctype === "string" ? record.reference_doctype : null,
		reference_name: typeof record.reference_name === "string" ? record.reference_name : null,
		created_at: typeof record.created_at === "string" ? record.created_at : "",
		data,
	} as CommeraWebhookEvent;
}

export async function parse_webhook_request(
	request: Request,
	options: ParseWebhookRequestOptions,
): Promise<CommeraWebhookEvent> {
	const signature = request.headers.get(WEBHOOK_SIGNATURE_HEADER);
	if (!signature) {
		throw new WebhookVerificationError("Missing webhook signature.", "missing_signature", 401);
	}
	// Verify raw wire bytes before UTF-8 decoding so BOMs and bytes are authenticated verbatim.
	const raw_bytes = new Uint8Array(await request.arrayBuffer());
	const valid = await verify_webhook_signature({
		secret: options.secret,
		body: raw_bytes,
		signature,
	});
	if (!valid) {
		throw new WebhookVerificationError("Invalid webhook signature.", "invalid_signature", 401);
	}

	let text: string;
	try {
		text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw_bytes);
	} catch {
		throw new WebhookVerificationError("Webhook body is not valid UTF-8.", "invalid_encoding", 400);
	}

	return parse_webhook_payload(text, {
		header_event: request.headers.get(WEBHOOK_EVENT_HEADER),
		header_event_id: request.headers.get(WEBHOOK_EVENT_ID_HEADER),
	});
}

/** Map a Commera webhook event to framework-neutral storefront cache invalidation targets. */
export function get_invalidation_targets(event: CommeraWebhookEvent): InvalidationTargets {
	const targets: InvalidationTargets = {
		products: [],
		collections: [],
		pages: [],
		shop: false,
		products_index: false,
		collections_index: false,
		all_products: false,
		all_collections: false,
		all_pages: false,
	};

	if (!is_known_webhook_event(event)) {
		return targets;
	}

	switch (event.event) {
		case "product_updated": {
			targets.products = dedupe_strings(event.data.handles);
			targets.products_index = true;
			targets.collections_index = true;
			// An unpublished or deleted product may have lost its handle.
			targets.all_products = Array.isArray(event.data.changed)
				? event.data.changed.includes("published")
				: false;
			return targets;
		}
		case "inventory_changed": {
			targets.products = dedupe_strings(event.data.handles);
			targets.products_index = true;
			return targets;
		}
		case "collection_updated": {
			if (typeof event.data.handle === "string" && event.data.handle.length > 0) {
				targets.collections = [event.data.handle];
			}
			targets.collections_index = true;
			targets.all_collections = true;
			return targets;
		}
		case "page_updated": {
			if (typeof event.data.route === "string" && event.data.route.length > 0) {
				targets.pages = [event.data.route];
			}
			targets.all_pages = true;
			return targets;
		}
		case "menu_updated": {
			targets.shop = true;
			return targets;
		}
		default:
			return targets;
	}
}

async function import_hmac_key(secret: string, usages: KeyUsage[]): Promise<CryptoKey> {
	return globalThis.crypto.subtle.importKey(
		"raw",
		new TextEncoder().encode(secret),
		{ name: "HMAC", hash: "SHA-256" },
		false,
		usages,
	);
}

function to_body_bytes(body: WebhookBodyInput): Uint8Array {
	if (typeof body === "string") {
		return new TextEncoder().encode(body);
	}
	return body instanceof Uint8Array ? body : new Uint8Array(body);
}

function to_buffer_source(bytes: Uint8Array): ArrayBuffer {
	const copy = new Uint8Array(bytes.byteLength);
	copy.set(bytes);
	return copy.buffer;
}

function dedupe_strings(values: unknown): string[] {
	if (!Array.isArray(values)) {
		return [];
	}
	return [
		...new Set(values.filter((value): value is string => typeof value === "string" && value.length > 0)),
	];
}
