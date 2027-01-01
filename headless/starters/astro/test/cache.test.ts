import type { CommeraWebhookEvent } from "@commera/sdk/webhooks";
import { describe, expect, it } from "vitest";

import { StorefrontCache } from "../src/lib/cache.js";

describe("StorefrontCache webhook invalidation", () => {
	it("caches entries and clears matching tags on product_updated and menu_updated", async () => {
		const cache = new StorefrontCache();
		let loads = 0;

		const first = await cache.get_or_load("product:mug-black", ["products", "product:mug-black"], async () => {
			loads += 1;
			return { title: "Enamel Mug" };
		});
		const second = await cache.get_or_load("product:mug-black", ["products", "product:mug-black"], async () => {
			loads += 1;
			return { title: "Updated Mug" };
		});

		expect(first.cache_hit).toBe(false);
		expect(second.cache_hit).toBe(true);
		expect(loads).toBe(1);

		await cache.get_or_load("shop:default", ["shop"], async () => ({ name: "Commera" }));

		const product_event: CommeraWebhookEvent = {
			id: "evt_1",
			event: "product_updated",
			reference_doctype: "Item",
			reference_name: "MUG",
			created_at: "",
			data: { item_code: "MUG", changed: ["price"], handles: ["mug-black"] },
		};
		const outcome = cache.invalidate_event(product_event);
		expect(outcome.cleared_entries).toBe(1);
		expect(cache.size).toBe(1);

		const menu_event: CommeraWebhookEvent = {
			id: "evt_2",
			event: "menu_updated",
			reference_doctype: "Commera Settings",
			reference_name: "Commera Settings",
			created_at: "",
			data: {},
		};
		expect(cache.invalidate_event(menu_event).cleared_entries).toBe(1);
		expect(cache.size).toBe(0);
	});
});
