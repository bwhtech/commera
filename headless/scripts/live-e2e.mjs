import assert from "node:assert/strict";

import {
	create_commera,
	generate_cart_token,
	is_cart_changed,
	is_forbidden,
	is_not_found,
	is_unauthorized,
} from "../packages/sdk/dist/index.js";
import { sign_webhook_body, WEBHOOK_EVENT_HEADER, WEBHOOK_SIGNATURE_HEADER } from "../packages/sdk/dist/webhooks/index.js";

const COMMERA_URL = process.env.COMMERA_URL ?? "http://sdk-live.localhost:8000";
const ASTRO_URL = process.env.ASTRO_URL ?? "http://127.0.0.1:4321";
const WEBHOOK_SECRET = process.env.COMMERA_WEBHOOK_SECRET ?? "whsec_live_e2e_test_secret_12345";

async function run_sdk_live_tests() {
	console.log(`\n[1/2] Running live @commera/sdk tests against ${COMMERA_URL}...`);
	const commera = create_commera({ base_url: COMMERA_URL });

	const shop = await commera.shop.get();
	assert.ok(shop.name.length > 0, "shop.name should be non-empty");
	assert.ok(shop.currency.length > 0, "shop.currency should be non-empty");
	console.log(`  ✓ shop.get(): "${shop.name}" (${shop.currency}, lang=${shop.localization.language.code})`);

	const localization = await commera.shop.get_localization();
	assert.equal(localization.language.code, shop.localization.language.code);
	console.log(`  ✓ shop.get_localization(): ${localization.available_languages.length} language(s)`);

	const countries = await commera.shop.list_countries();
	assert.ok(countries.length > 0, "expected at least one country");
	console.log(`  ✓ shop.list_countries(): ${countries.length} countries`);

	const pages = await commera.shop.list_pages();
	const about_page = await commera.shop.get_page("about-headless");
	assert.equal(about_page.handle, "about-headless");
	console.log(`  ✓ shop.list_pages() (${pages.length}) & shop.get_page("${about_page.handle}")`);

	const sitemap = await commera.shop.get_sitemap({ kind: "products", page: 1 });
	assert.ok((sitemap.products?.length ?? 0) > 0, "expected products in sitemap");
	console.log(`  ✓ shop.get_sitemap(): ${sitemap.products?.length} products on page 1`);

	const translations = await commera.shop.get_translations("en");
	assert.equal(typeof translations, "object");
	console.log(`  ✓ shop.get_translations("en"): ${Object.keys(translations).length} keys`);

	const collections = await commera.collections.get_list();
	assert.ok(collections.length > 0, "expected demo collections");
	const first_collection = await commera.collections.get(collections[0].handle);
	assert.equal(first_collection.handle, collections[0].handle);
	console.log(`  ✓ collections.get_list() (${collections.length}) & collections.get("${first_collection.handle}")`);

	const catalog = await commera.products.get_list({ page_size: 12, sort: "price_low" });
	assert.ok(catalog.products.length > 0, "expected demo products");
	const available_card = catalog.products.find((p) => p.available) ?? catalog.products[0];
	const product = await commera.products.get(available_card.handle);
	assert.equal(product.handle, available_card.handle);
	assert.ok(product.variants.length > 0, "expected product variants");
	console.log(`  ✓ products.get_list() (${catalog.total} total) & products.get("${product.handle}", ${product.variants.length} variants)`);

	const wishlist_prices = await commera.products.get_wishlist_prices([product.handle]);
	assert.equal(wishlist_prices[0]?.handle, product.handle);
	console.log(`  ✓ products.get_wishlist_prices(): price=${wishlist_prices[0]?.price} ${wishlist_prices[0]?.currency ?? ""}`);

	const query_word = product.title.split(/\s+/)[0] ?? "a";
	const typeahead = await commera.search.get_typeahead(query_word, 5);
	assert.equal(typeahead.query, query_word);
	const recs = await commera.search.get_recommendations(product.handle, 4);
	assert.ok(Array.isArray(recs));
	console.log(`  ✓ search.get_typeahead("${query_word}") (${typeahead.products.length} hits) & get_recommendations() (${recs.length})`);

	const reviews = await commera.reviews.get_list(product.id, { page_length: 5 });
	assert.equal(typeof reviews.review_count, "number");
	console.log(`  ✓ reviews.get_list("${product.id}"): ${reviews.review_count} reviews`);

	const payment_methods = await commera.checkout.list_payment_methods();
	const pickup_locations = await commera.checkout.list_pickup_locations();
	assert.ok(Array.isArray(payment_methods));
	assert.ok(Array.isArray(pickup_locations));
	console.log(`  ✓ checkout.list_payment_methods() (${payment_methods.length}) & list_pickup_locations() (${pickup_locations.length})`);

	// Guest cart lifecycle with X-Commera-Cart-Token
	const sellable_variant = product.variants.find((v) => v.available) ?? product.variants[0];
	const guest = commera.with_context({
		cart_token: generate_cart_token(),
		buyer_ip: "203.0.113.42",
	});

	assert.equal(await guest.cart.get(), null, "fresh guest cart should be null");
	const added = await guest.cart.add_lines([{ item_code: sellable_variant.id, qty: 2 }]);
	assert.equal(added.total_quantity, 2);
	const line_id = added.lines[0]?.line_id;
	assert.ok(line_id, "added cart line should have line_id");

	const updated = await guest.cart.update_lines([{ line_id, qty: 3 }]);
	assert.equal(updated.total_quantity, 3);

	const replaced = await guest.cart.set_lines([{ line_id, qty: 1 }], updated.revision);
	assert.equal(replaced?.total_quantity, 1);

	let stale_error;
	try {
		await guest.cart.set_lines([{ line_id, qty: 2 }], updated.revision);
	} catch (error) {
		stale_error = error;
	}
	assert.equal(is_cart_changed(stale_error), true, "stale revision must raise CartChangedError");

	const checkout_url = await guest.cart.get_checkout_url();
	assert.ok(checkout_url.startsWith(`${COMMERA_URL}/api/v2/method/commera.api.storefront.cart.open_checkout?`));
	const handoff = await fetch(checkout_url, { redirect: "manual" });
	assert.equal(handoff.status, 302, "open_checkout should redirect to /storefront-cart");
	assert.ok(handoff.headers.get("location")?.includes("/storefront-cart"), "redirect should target /storefront-cart");

	const emptied = await guest.cart.remove_lines([line_id]);
	assert.equal(emptied.total_quantity, 0);
	console.log(`  ✓ cart lifecycle: add -> update -> set_lines -> CartChangedError -> get_checkout_url (302) -> remove`);

	// Live error guards
	let not_found_err;
	try {
		await commera.products.get("nonexistent-product-handle-live-e2e");
	} catch (error) {
		not_found_err = error;
	}
	assert.equal(is_not_found(not_found_err), true, "missing product should trigger is_not_found");

	let auth_err;
	try {
		await commera.account.get_profile();
	} catch (error) {
		auth_err = error;
	}
	assert.equal(is_forbidden(auth_err) || is_unauthorized(auth_err), true, "guest profile read must fail auth");
	console.log("  ✓ live error guards: is_not_found & is_forbidden/is_unauthorized");

	return {
		collection_handle: first_collection.handle,
		product_handle: product.handle,
		item_code: sellable_variant.id,
		product_title: product.title,
	};
}

function extract_cookie_header(response) {
	const set_cookies = response.headers.getSetCookie?.() ?? [];
	return set_cookies.map((raw) => raw.split(";")[0]).filter(Boolean).join("; ");
}

async function run_astro_e2e_tests(fixture) {
	console.log(`\n[2/2] Running live Astro headless storefront E2E against ${ASTRO_URL}...`);

	const home_res = await fetch(`${ASTRO_URL}/`);
	assert.equal(home_res.status, 200);
	const home_html = await home_res.text();
	assert.ok(home_html.includes("/products/"), "home page should list live products");
	const sorted_res = await fetch(`${ASTRO_URL}/?sort=price_low`);
	assert.equal(sorted_res.status, 200);
	assert.ok((await sorted_res.text()).includes(fixture.product_handle), "sorted catalog should include cheapest product");
	console.log("  ✓ GET / and GET /?sort=price_low (200, live catalog rendered)");

	const col_res = await fetch(`${ASTRO_URL}/collections/${fixture.collection_handle}`);
	assert.equal(col_res.status, 200);
	console.log(`  ✓ GET /collections/${fixture.collection_handle} (200)`);

	const pdp_res = await fetch(`${ASTRO_URL}/products/${fixture.product_handle}`);
	assert.equal(pdp_res.status, 200);
	const pdp_html = await pdp_res.text();
	assert.ok(pdp_html.includes(fixture.product_title), "PDP should render product title");
	console.log(`  ✓ GET /products/${fixture.product_handle} (200, PDP rendered)`);

	const page_res = await fetch(`${ASTRO_URL}/pages/about-headless`);
	assert.equal(page_res.status, 200);
	assert.ok((await page_res.text()).includes("Powered by Commera and @commera/sdk."));
	console.log("  ✓ GET /pages/about-headless (200, CMS page rendered)");

	const search_res = await fetch(`${ASTRO_URL}/api/search?q=${encodeURIComponent(fixture.product_title.split(" ")[0] ?? "a")}`);
	assert.equal(search_res.status, 200);
	const search_json = await search_res.json();
	assert.ok(Array.isArray(search_json.products));
	console.log(`  ✓ GET /api/search (200, ${search_json.products.length} hits)`);

	// Cross-origin form POST must be rejected by Astro's built-in CSRF origin check
	const csrf_res = await fetch(`${ASTRO_URL}/api/cart`, {
		method: "POST",
		headers: {
			"Content-Type": "application/x-www-form-urlencoded",
			Origin: "https://evil.example",
		},
		body: `action=add&item_code=${encodeURIComponent(fixture.item_code)}&qty=1`,
	});
	assert.equal(csrf_res.status, 403, "cross-origin form POST must be blocked with 403");

	// Guest cart through Astro API + HttpOnly cookie -> hosted checkout URL
	const add_res = await fetch(`${ASTRO_URL}/api/cart`, {
		method: "POST",
		headers: {
			"Content-Type": "application/json",
			Accept: "application/json",
			Origin: ASTRO_URL,
		},
		body: JSON.stringify({ action: "add", item_code: fixture.item_code, qty: 2 }),
	});
	assert.equal(add_res.status, 200);
	const cookie_header = extract_cookie_header(add_res);
	assert.ok(cookie_header.includes("commera_cart_token="), "add should set commera_cart_token cookie");
	const add_json = await add_res.json();
	assert.equal(add_json.cart.total_quantity, 2);

	const cart_page_res = await fetch(`${ASTRO_URL}/cart`, { headers: { Cookie: cookie_header } });
	assert.equal(cart_page_res.status, 200);
	assert.ok((await cart_page_res.text()).includes("Proceed to checkout"));

	const checkout_res = await fetch(`${ASTRO_URL}/api/checkout`, {
		method: "POST",
		headers: { Cookie: cookie_header, Accept: "application/json", Origin: ASTRO_URL },
	});
	assert.equal(checkout_res.status, 200);
	const checkout_json = await checkout_res.json();
	assert.ok(checkout_json.checkout_url.includes("open_checkout?code="));
	console.log("  ✓ CSRF 403 on cross-origin form POST; same-origin POST /api/cart -> GET /cart -> POST /api/checkout (200)");

	// OAuth login initiation + open-redirect protection
	const evil_login_res = await fetch(`${ASTRO_URL}/account/login?return_to=${encodeURIComponent("/\\evil.com")}`, {
		redirect: "manual",
	});
	assert.equal(evil_login_res.status, 302);
	const login_res = await fetch(`${ASTRO_URL}/account/login`, { redirect: "manual" });
	assert.equal(login_res.status, 302);
	const login_loc = login_res.headers.get("location") ?? "";
	assert.ok(login_loc.startsWith(`${COMMERA_URL}/storefront-login?`), `unexpected login redirect: ${login_loc}`);
	assert.ok(login_loc.includes("code_challenge_method%3DS256"));
	console.log("  ✓ GET /account/login (302 to Commera /storefront-login with PKCE S256)");

	// Webhook rejection + signed invalidation
	const bad_wh = await fetch(`${ASTRO_URL}/api/webhooks/commera`, {
		method: "POST",
		headers: {
			"Content-Type": "application/json",
			[WEBHOOK_SIGNATURE_HEADER]: "invalid",
		},
		body: "{}",
	});
	assert.equal(bad_wh.status, 401);

	const health_before = await (await fetch(`${ASTRO_URL}/api/health`)).json();
	assert.ok(health_before.cache_entries > 0, "expected populated SSR cache before webhook");

	const wh_body = JSON.stringify({
		id: "evt_live_e2e_1",
		event: "product_updated",
		reference_doctype: "Item",
		reference_name: fixture.item_code,
		created_at: new Date().toISOString(),
		data: { item_code: fixture.item_code, changed: ["price"], handles: [fixture.product_handle] },
	});
	const wh_sig = await sign_webhook_body(WEBHOOK_SECRET, wh_body);
	const good_wh = await fetch(`${ASTRO_URL}/api/webhooks/commera`, {
		method: "POST",
		headers: {
			"Content-Type": "application/json",
			[WEBHOOK_SIGNATURE_HEADER]: wh_sig,
			[WEBHOOK_EVENT_HEADER]: "product_updated",
		},
		body: wh_body,
	});
	assert.equal(good_wh.status, 200);
	const wh_json = await good_wh.json();
	assert.equal(wh_json.received, true);
	assert.ok(wh_json.cleared_entries >= 1, `expected cache entries cleared, got ${wh_json.cleared_entries}`);
	console.log(`  ✓ POST /api/webhooks/commera: 401 on bad sig, 200 on signed event (${wh_json.cleared_entries} cache entries cleared)`);
}

const fixture = await run_sdk_live_tests();
await run_astro_e2e_tests(fixture);
console.log("\nALL LIVE SDK + ASTRO HEADLESS E2E CHECKS PASSED.");
