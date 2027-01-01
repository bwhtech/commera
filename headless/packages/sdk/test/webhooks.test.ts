import { createHmac } from "node:crypto";
import { describe, expect, it } from "vitest";

import {
	type CommeraWebhookEvent,
	get_invalidation_targets,
	is_known_webhook_event,
	parse_webhook_payload,
	parse_webhook_request,
	sign_webhook_body,
	verify_webhook_signature,
	WEBHOOK_EVENT_HEADER,
	WEBHOOK_EVENT_ID_HEADER,
	WEBHOOK_SIGNATURE_HEADER,
	WebhookVerificationError,
} from "../src/webhooks/index.js";

describe("@commera/sdk/webhooks", () => {
	const secret = "whsec_commera_test_secret";

	it("matches Commera Python HMAC-SHA256 Base64 signatures for ASCII and Arabic bodies", async () => {
		const python_body = JSON.stringify({
			id: "evt_001",
			event: "product_updated",
			reference_doctype: "Item",
			reference_name: "ENAMEL-MUG",
			created_at: "2026-01-01 10:00:00",
			data: { item_code: "ENAMEL-MUG", changed: ["price"], handles: ["enamel-mug-black"] },
		});
		const python_signature = "2IHaqwambcPSYU5H/TA/hvCLLNdIFQTj9sIecTqEAc4=";
		expect(await sign_webhook_body(secret, python_body)).toBe(python_signature);
		expect(
			await verify_webhook_signature({ secret, body: python_body, signature: python_signature }),
		).toBe(true);

		const bodies = [
			python_body,
			JSON.stringify({
				id: "evt_002",
				event: "page_updated",
				reference_doctype: "Shop Web Page",
				reference_name: "من-نحن",
				created_at: "2026-01-01 10:00:00",
				data: { route: "about-us" },
			}),
		];

		for (const body of bodies) {
			const expected = createHmac("sha256", secret).update(body, "utf8").digest("base64");
			const signed = await sign_webhook_body(secret, body);
			expect(signed).toBe(expected);
			expect(await verify_webhook_signature({ secret, body, signature: signed })).toBe(true);
			expect(await verify_webhook_signature({ secret, body: `${body} `, signature: signed })).toBe(
				false,
			);
			expect(await verify_webhook_signature({ secret: "wrong", body, signature: signed })).toBe(
				false,
			);
		}
	});

	it("verifies and parses a signed webhook Request", async () => {
		const body = JSON.stringify({
			id: "evt_prod_1",
			event: "product_updated",
			reference_doctype: "Item",
			reference_name: "MUG-1",
			created_at: "2026-01-01 12:00:00",
			data: { item_code: "MUG-1", changed: ["price"], handles: ["mug-black", "mug-white"] },
		});
		const signature = await sign_webhook_body(secret, body);
		const request = new Request("https://shop.example.com/api/webhooks/commera", {
			method: "POST",
			headers: {
				"Content-Type": "application/json",
				[WEBHOOK_SIGNATURE_HEADER]: signature,
				[WEBHOOK_EVENT_HEADER]: "product_updated",
				[WEBHOOK_EVENT_ID_HEADER]: "evt_prod_1",
			},
			body,
		});

		const event = await parse_webhook_request(request, { secret });
		expect(event.id).toBe("evt_prod_1");
		expect(event.event).toBe("product_updated");
		if (is_known_webhook_event(event) && event.event === "product_updated") {
			expect(event.data.handles).toEqual(["mug-black", "mug-white"]);
		}
	});

	it("rejects missing signatures, bad signatures, invalid JSON, and mismatched event headers", async () => {
		const missing_req = new Request("https://shop.example.com/api/webhooks/commera", {
			method: "POST",
			body: "{}",
		});
		await expect(parse_webhook_request(missing_req, { secret })).rejects.toMatchObject({
			name: "WebhookVerificationError",
			code: "missing_signature",
			status: 401,
		});

		const bad_sig_req = new Request("https://shop.example.com/api/webhooks/commera", {
			method: "POST",
			headers: { [WEBHOOK_SIGNATURE_HEADER]: "not-a-valid-sig" },
			body: "{}",
		});
		await expect(parse_webhook_request(bad_sig_req, { secret })).rejects.toMatchObject({
			code: "invalid_signature",
			status: 401,
		});

		const bad_json = "{not json";
		const bad_json_req = new Request("https://shop.example.com/api/webhooks/commera", {
			method: "POST",
			headers: { [WEBHOOK_SIGNATURE_HEADER]: await sign_webhook_body(secret, bad_json) },
			body: bad_json,
		});
		await expect(parse_webhook_request(bad_json_req, { secret })).rejects.toMatchObject({
			code: "invalid_json",
			status: 400,
		});

		const mismatch_body = JSON.stringify({ id: "1", event: "menu_updated", data: {} });
		const mismatch_req = new Request("https://shop.example.com/api/webhooks/commera", {
			method: "POST",
			headers: {
				[WEBHOOK_SIGNATURE_HEADER]: await sign_webhook_body(secret, mismatch_body),
				[WEBHOOK_EVENT_HEADER]: "page_updated",
			},
			body: mismatch_body,
		});
		let mismatch_error: unknown;
		try {
			await parse_webhook_request(mismatch_req, { secret });
		} catch (error) {
			mismatch_error = error;
		}
		expect(mismatch_error).toBeInstanceOf(WebhookVerificationError);
		expect(mismatch_error).toMatchObject({
			code: "event_mismatch",
			status: 400,
		});
	});

	it("authenticates raw request bytes verbatim, including UTF-8 BOM prefixes", async () => {
		const plain_json = '{"id":"evt_bom","event":"menu_updated","data":{}}';
		const bom_bytes = new Uint8Array([0xef, 0xbb, 0xbf, ...new TextEncoder().encode(plain_json)]);

		const sig_without_bom = await sign_webhook_body(secret, plain_json);
		const forged_bom_req = new Request("https://shop.example.com/api/webhooks/commera", {
			method: "POST",
			headers: { [WEBHOOK_SIGNATURE_HEADER]: sig_without_bom },
			body: bom_bytes,
		});
		await expect(parse_webhook_request(forged_bom_req, { secret })).rejects.toMatchObject({
			code: "invalid_signature",
			status: 401,
		});

		const sig_with_bom = await sign_webhook_body(secret, bom_bytes);
		const valid_bom_req = new Request("https://shop.example.com/api/webhooks/commera", {
			method: "POST",
			headers: { [WEBHOOK_SIGNATURE_HEADER]: sig_with_bom },
			body: bom_bytes,
		});
		// Valid raw bytes with BOM authenticate cleanly; JSON.parse rejects raw leading BOM unless stripped.
		await expect(parse_webhook_request(valid_bom_req, { secret })).rejects.toMatchObject({
			code: "invalid_json",
			status: 400,
		});
	});

	it("handles carrier and warehouse order_returned events plus unknown future events", () => {
		const carrier_return = parse_webhook_payload(
			JSON.stringify({
				id: "evt_ret_1",
				event: "order_returned",
				reference_doctype: "Sales Order",
				reference_name: "SAL-ORD-1",
				created_at: "2027-01-01 00:00:00",
				data: { status: "Returned", partial: false },
			}),
		);
		expect(is_known_webhook_event(carrier_return)).toBe(true);
		if (is_known_webhook_event(carrier_return) && carrier_return.event === "order_returned") {
			expect(carrier_return.data.delivery_note).toBeUndefined();
		}

		const warehouse_return = parse_webhook_payload(
			JSON.stringify({
				id: "evt_ret_2",
				event: "order_returned",
				reference_doctype: "Sales Order",
				reference_name: "SAL-ORD-2",
				created_at: "2027-01-01 00:00:00",
				data: { status: "Partially Returned", partial: true, delivery_note: "MAT-DN-RET-1" },
			}),
		);
		if (is_known_webhook_event(warehouse_return) && warehouse_return.event === "order_returned") {
			expect(warehouse_return.data.delivery_note).toBe("MAT-DN-RET-1");
		}

		const future_event = parse_webhook_payload(
			JSON.stringify({
				id: "evt_future",
				event: "subscription_renewed",
				data: { plan: "pro" },
			}),
		);
		expect(is_known_webhook_event(future_event)).toBe(false);
		expect(get_invalidation_targets(future_event).shop).toBe(false);
	});

	it("computes cache invalidation targets for every storefront event", () => {
		const product_price: CommeraWebhookEvent = {
			id: "1",
			event: "product_updated",
			reference_doctype: "Item",
			reference_name: "MUG",
			created_at: "",
			data: { item_code: "MUG", changed: ["price"], handles: ["mug-black", "mug-black"] },
		};
		expect(get_invalidation_targets(product_price)).toEqual({
			products: ["mug-black"],
			collections: [],
			pages: [],
			shop: false,
			products_index: true,
			collections_index: true,
			all_products: false,
			all_collections: false,
			all_pages: false,
		});

		const product_unpublish: CommeraWebhookEvent = {
			...product_price,
			data: { item_code: "MUG", changed: ["published"], handles: [] },
		};
		expect(get_invalidation_targets(product_unpublish).all_products).toBe(true);

		const stock: CommeraWebhookEvent = {
			id: "2",
			event: "inventory_changed",
			reference_doctype: "Item",
			reference_name: "MUG-S",
			created_at: "",
			data: { warehouse: "Main", actual_qty: 5, available_qty: 5, handles: ["mug-black"] },
		};
		expect(get_invalidation_targets(stock)).toEqual({
			products: ["mug-black"],
			collections: [],
			pages: [],
			shop: false,
			products_index: true,
			collections_index: false,
			all_products: false,
			all_collections: false,
			all_pages: false,
		});

		const collection: CommeraWebhookEvent = {
			id: "3",
			event: "collection_updated",
			reference_doctype: "Item Group",
			reference_name: "Enamelware",
			created_at: "",
			data: { handle: "enamelware" },
		};
		expect(get_invalidation_targets(collection)).toEqual({
			products: [],
			collections: ["enamelware"],
			pages: [],
			shop: false,
			products_index: false,
			collections_index: true,
			all_products: false,
			all_collections: true,
			all_pages: false,
		});

		const page: CommeraWebhookEvent = {
			id: "4",
			event: "page_updated",
			reference_doctype: "Shop Web Page",
			reference_name: "about",
			created_at: "",
			data: { route: "about" },
		};
		expect(get_invalidation_targets(page)).toEqual({
			products: [],
			collections: [],
			pages: ["about"],
			shop: false,
			products_index: false,
			collections_index: false,
			all_products: false,
			all_collections: false,
			all_pages: true,
		});

		const menu: CommeraWebhookEvent = {
			id: "5",
			event: "menu_updated",
			reference_doctype: "Commera Settings",
			reference_name: "Commera Settings",
			created_at: "",
			data: {},
		};
		expect(get_invalidation_targets(menu).shop).toBe(true);

		const order: CommeraWebhookEvent = {
			id: "6",
			event: "order_placed",
			reference_doctype: "Sales Order",
			reference_name: "SAL-ORD-1",
			created_at: "",
			data: {},
		};
		expect(get_invalidation_targets(order)).toEqual({
			products: [],
			collections: [],
			pages: [],
			shop: false,
			products_index: false,
			collections_index: false,
			all_products: false,
			all_collections: false,
			all_pages: false,
		});
	});
});
