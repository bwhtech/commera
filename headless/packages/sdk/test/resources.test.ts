import { describe, expect, it } from "vitest";

import {
	type CartDiscountCode,
	create_commera,
	generate_cart_token,
	get_variant_options,
	type Product,
	select_variant,
} from "../src/index.js";

interface RecordedCall {
	method: string;
	url: URL;
	body: Record<string, unknown> | undefined;
}

function create_mock_client(handler: (call: RecordedCall) => unknown) {
	const calls: RecordedCall[] = [];
	const client = create_commera({
		base_url: "http://internal.commera:8000",
		public_url: "https://shop.example.com",
		fetch: async (input, init) => {
			const call: RecordedCall = {
				method: init?.method ?? "GET",
				url: new URL(String(input)),
				body:
					typeof init?.body === "string"
						? (JSON.parse(init.body) as Record<string, unknown>)
						: undefined,
			};
			calls.push(call);
			const data = handler(call);
			return new Response(JSON.stringify({ data }), {
				status: 200,
				headers: { "Content-Type": "application/json" },
			});
		},
	});
	return { client, calls };
}

describe("Storefront API resources", () => {
	it("encodes product list filters with integer on_sale and comma-joined facets", async () => {
		const { client, calls } = create_mock_client(() => ({
			products: [],
			total: 0,
			page: 1,
			page_size: 24,
			facets: { brands: [], colors: [], sizes: [], options: [], price: { min: 0, max: 0, currency: "USD" } },
		}));

		await client.products.get_list({
			collection: "enamelware",
			brands: ["Falcon", "Crow Canyon"],
			colors: [],
			sizes: ["M", "L"],
			on_sale: true,
			min_price: 10,
			max_price: 100,
			sort: "price_low",
			page: 2,
			page_size: 12,
		});

		const call = calls[0]!;
		expect(call.method).toBe("GET");
		expect(call.url.pathname).toBe("/api/v2/method/commera.api.storefront.products.get_products");
		expect(call.url.searchParams.get("collection")).toBe("enamelware");
		expect(call.url.searchParams.get("brands")).toBe("Falcon,Crow Canyon");
		expect(call.url.searchParams.get("colors")).toBeNull();
		expect(call.url.searchParams.get("sizes")).toBe("M,L");
		expect(call.url.searchParams.get("on_sale")).toBe("1");
		expect(call.url.searchParams.get("sort")).toBe("price_low");
		expect(call.url.searchParams.get("page")).toBe("2");
		expect(call.url.searchParams.get("page_size")).toBe("12");
	});

	it("serializes handles as JSON for get_wishlist_prices", async () => {
		const { client, calls } = create_mock_client(() => []);
		await client.products.get_wishlist_prices(["enamel-mug-black", "enamel-plate-white"]);

		const call = calls[0]!;
		expect(call.url.pathname).toBe(
			"/api/v2/method/commera.api.storefront.products.get_wishlist_prices",
		);
		expect(call.url.searchParams.get("handles")).toBe(
			JSON.stringify(["enamel-mug-black", "enamel-plate-white"]),
		);
	});

	it("resolves checkout, invoice, payment, and quote URLs against public_url", async () => {
		const { client } = create_mock_client((call) => {
			if (call.url.pathname.endsWith("cart.get_checkout_url")) {
				return { path: "/api/v2/method/commera.api.storefront.cart.open_checkout?code=abc" };
			}
			if (call.url.pathname.endsWith("orders.get_invoice_url")) {
				return "/api/method/frappe.utils.print_format.download_pdf?name=SINV-001";
			}
			if (call.url.pathname.endsWith("checkout.start_payment")) {
				return { redirect_url: "/order-confirmation?id=QTN-1", reference_id: "QTN-1" };
			}
			if (call.url.pathname.endsWith("wholesale.start_quote_payment")) {
				return { order_url: "https://pay.stripe.com/session_123", reference_id: "PR-1" };
			}
			return null;
		});

		expect(await client.cart.get_checkout_url()).toBe(
			"https://shop.example.com/api/v2/method/commera.api.storefront.cart.open_checkout?code=abc",
		);
		expect(await client.orders.get_invoice_url("SAL-ORD-001")).toBe(
			"https://shop.example.com/api/method/frappe.utils.print_format.download_pdf?name=SINV-001",
		);
		expect(await client.checkout.start_payment({ payment_method: "Cash on Delivery" })).toEqual({
			redirect_url: "https://shop.example.com/order-confirmation?id=QTN-1",
			reference_id: "QTN-1",
		});
		expect(
			await client.wholesale.start_quote_payment({
				quote_name: "SAL-QTN-001",
				payment_mode: "Stripe",
			}),
		).toEqual({
			order_url: "https://pay.stripe.com/session_123",
			reference_id: "PR-1",
		});
	});

	it("hits the expected endpoints across shop, search, reviews, account, wishlist, gift_cards, and wholesale", async () => {
		const { client, calls } = create_mock_client(() => ({}));

		await client.shop.get_translations("ar");
		await client.search.get_typeahead("mug", 5);
		await client.reviews.get_list("VAR-1", { start: 0, page_length: 10 });
		await client.account.list_orders({ page: 2, page_size: 15 });
		await client.wishlist.add("enamel-mug-black");
		await client.gift_cards.check_balance("GIFT-1234");
		await client.wholesale.request_quote({ po_no: "PO-99", lines: [{ item_code: "MUG-1", qty: 50 }] });
		await client.orders.request_return("SAL-ORD-001", [
			{ item_code: "MUG-1", qty: 1, reason: "Damaged", comment: "Handle cracked" },
		]);
		await client.request("custom_plugin.ping", { params: { ok: true } });

		expect(calls.map((c) => `${c.method} ${c.url.pathname}`)).toEqual([
			"GET /api/v2/method/commera.api.storefront.translations.get_translations",
			"GET /api/v2/method/commera.api.storefront.search.get_typeahead",
			"GET /api/v2/method/commera.api.storefront.reviews.get_reviews",
			"GET /api/v2/method/commera.api.storefront.account.list_orders",
			"POST /api/v2/method/commera.api.storefront.wishlist.add_to_wishlist",
			"POST /api/v2/method/commera.api.storefront.gift_cards.check_balance",
			"POST /api/v2/method/commera.api.storefront.wholesale.request_quote",
			"POST /api/v2/method/commera.api.storefront.orders.request_return",
			"GET /api/v2/method/commera.api.storefront.custom_plugin.ping",
		]);
		expect(calls[7]?.body).toEqual({
			name: "SAL-ORD-001",
			items: [{ item_code: "MUG-1", qty: 1, reason: "Damaged", comment: "Handle cracked" }],
		});
	});

	it("selects product variants by source option value while skipping sibling color links", () => {
		const product: Pick<Product, "options" | "variants"> = {
			options: [
				{
					name: "Color",
					values: [
						{ name: "Black", value: "Black", handle: "mug-black", selected: true },
						{ name: "White", value: "White", handle: "mug-white", selected: false },
					],
				},
				{
					name: "Size",
					values: [
						{ name: "صغير", value: "S" },
						{ name: "كبير", value: "L" },
					],
				},
			],
			variants: [
				{
					id: "MUG-BLK-S",
					title: "صغير",
					size: "S",
					options: [{ name: "Size", value: "S" }],
					price: 12,
					compare_at_price: null,
					unit: null,
					available: true,
					quantity_available: 4,
				},
				{
					id: "MUG-BLK-L",
					title: "كبير",
					size: "L",
					options: [{ name: "Size", value: "L" }],
					price: 15,
					compare_at_price: null,
					unit: null,
					available: true,
					quantity_available: 2,
				},
			],
		};

		expect(get_variant_options(product).map((option) => option.name)).toEqual(["Size"]);
		expect(select_variant(product, { Size: "L" })?.id).toBe("MUG-BLK-L");
		expect(select_variant(product, { Size: "كبير" })).toBeNull();
	});

	it("generates guest cart tokens matching Commera's backend regex", () => {
		const token = generate_cart_token();
		expect(token).toMatch(/^[A-Za-z0-9_-]{32,128}$/);
	});

	it("accepts retired cart discount codes with null discount_class", async () => {
		const retired_code = {
			code: "OLD50",
			title: "OLD50",
			discount_class: null,
			applied: false,
			reason: "This code is no longer valid.",
			removed: false,
		} satisfies CartDiscountCode;

		const { client } = create_mock_client(() => ({
			name: "CART-1",
			version: "v1",
			revision: 1,
			attributes: {},
			market: "primary",
			currency: "INR",
			discount_codes: [retired_code],
			applied_gift_cards: [],
			automatic_discounts: [],
			lines: [],
			total_quantity: 0,
			discounts: [],
			subtotal: 0,
			order_discount: 0,
			total: 0,
			gift_card_total: 0,
			amount_due: 0,
			digital_only: false,
			contains_gift_card: false,
			estimated_tax: null,
			free_delivery_above: null,
			free_delivery_shortfall: 0,
		}));

		const cart = await client.cart.get();
		expect(cart?.discount_codes[0]?.discount_class).toBeNull();
	});
});
