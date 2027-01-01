# `@commera/sdk`

Typed TypeScript SDK for headless [Commera](https://commera.app) storefronts, customer OAuth, and signed webhooks. Built on standard `fetch` and Web Crypto with zero runtime dependencies, so it runs on Node 20+, Cloudflare Workers, Deno, Bun, Vercel Edge, and browsers.

> **ESM package:** Requires Node 20+ (and `moduleResolution: "NodeNext"` or `"Bundler"` in TypeScript). Node 20.19+ and Node 22.12+ can load it via `import` or `require()`.

## Install

```bash
pnpm add @commera/sdk
# or
npm install @commera/sdk
```

## Quick start

Create one shared base client, then call `with_context(...)` per SSR request so tokens, guest carts, locales, markets, and request headers stay isolated across concurrent requests.

```ts
import { create_commera, generate_cart_token } from "@commera/sdk";

export const commera = create_commera({
	base_url: process.env.COMMERA_URL!,
	public_url: process.env.COMMERA_PUBLIC_URL,
	locale: "en",
	country: "US",
});

// Inside a server component, server function, or route handler:
const shopper = commera.with_context({
	access_token, // OAuth Bearer token for signed-in shoppers
	cart_token: cart_token ?? generate_cart_token(),
	buyer_ip, // Optional; Frappe honors X-Forwarded-For only from private/loopback peers
	locale: "ar",
	country: "SA",
});

const page = await shopper.products.get_list({
	collection: "enamelware",
	on_sale: true,
	page_size: 24,
});

const cart = await shopper.cart.add_lines([
	{ item_code: "MUG-BLK-M", qty: 2 },
]);

const checkout_url = await shopper.cart.get_checkout_url();
```

### About `buyer_ip` and guest rate limits

When `buyer_ip` is set, the SDK forwards it as `X-Forwarded-For`. Frappe only trusts `X-Forwarded-For` when the TCP peer connecting to Commera is on a loopback or private network (and ignores it under `bench start`). When deploying on public egress hosts such as Vercel or Cloudflare Workers, all guest requests share one storefront rate-limit bucket unless your storefront talks to Commera over a private network or trusted proxy. Only pass `buyer_ip` from a verified socket address or trusted ingress proxy — never from an untrusted client header.

## Resources

Every method, option, and response field uses `snake_case` matching Commera's Storefront API (`/api/v2/method/commera.api.storefront.*`):

- `shop` — store metadata, localization, content pages, sitemaps, countries, address formats, UI translations, and newsletter signup.
- `products` — filtered product grids, product detail, wishlist price lookups, back-in-stock alerts, plus `get_variant_options` and `select_variant` helpers. *(Note: multi-value filter arrays such as `brands`, `colors`, and `sizes` are comma-joined on the wire, so individual filter values cannot contain commas.)*
- `collections` — collection listings and detail.
- `search` — typeahead suggestions, card typeahead, and product recommendations.
- `reviews` — product review listings, submissions, and edits.
- `cart` — server cart reads, line mutations (`add_lines`, `update_lines`, `set_lines`, `remove_lines`), discount codes, gift cards, guest cart adoption, and hosted checkout handoff (`get_checkout_url`).
- `checkout` — full custom headless checkout (`set_addresses`, pickup locations, shipping options, payment methods, `start_payment`, `complete`, and abandoned-checkout email capture).
- `account` — profile, saved addresses, and order history.
- `orders` — cancellation, returns, invoice URLs, tracking, and guest order links.
- `wishlist` — shopper wishlist reads and mutations.
- `gift_cards` — balance lookup, shopper wallet, and tokenized card view.
- `wholesale` — B2B applications, PO numbers, quote requests, buyer quote listings, quote payment, and quote decline.
- `request(method, options)` — typed escape hatch for custom Commera plugins or new storefront endpoints.

## Customer OAuth (`@commera/sdk/oauth`)

> **Server-only:** `@commera/sdk/oauth` requires your `COMMERA_OAUTH_CLIENT_SECRET`. Never call `exchange_code`, `refresh_tokens`, or `revoke_token` from browser code.

Uses Commera's `/storefront-login` page and Frappe OAuth 2.0 with PKCE (`S256`):

```ts
import {
	create_pkce_pair,
	exchange_code,
	get_sign_in_url,
} from "@commera/sdk/oauth";

const pkce = await create_pkce_pair();
// Store pkce.code_verifier and pkce.state in an encrypted HttpOnly cookie, then redirect:
const login_url = get_sign_in_url({
	public_url: process.env.COMMERA_PUBLIC_URL!,
	client_id: process.env.COMMERA_OAUTH_CLIENT_ID!,
	redirect_uri: "https://shop.example.com/account/authorize",
	code_challenge: pkce.code_challenge,
	state: pkce.state,
	locale: "en",
});

// In your /account/authorize callback:
// 1. Read and delete (consume) the HttpOnly PKCE state cookie immediately.
// 2. Verify `code` is present and `query_state === stored_state`.
// 3. Exchange the code server-side:
const tokens = await exchange_code({
	base_url: process.env.COMMERA_URL!,
	client_id: process.env.COMMERA_OAUTH_CLIENT_ID!,
	client_secret: process.env.COMMERA_OAUTH_CLIENT_SECRET!,
	code,
	code_verifier: stored_code_verifier,
	redirect_uri: "https://shop.example.com/account/authorize",
});
```

## Signed webhooks (`@commera/sdk/webhooks`)

Verify `X-Commera-Hmac-Sha256` signatures over the raw request bytes with Web Crypto and map events to cache invalidation targets for Next.js, TanStack Start, or Astro. Commera delivers webhooks at least once, so deduplicate non-idempotent side effects using `event.id` (`X-Commera-Event-Id`). Note that `order_*` events also include Commera's order snapshot fields in `event.data` alongside event-specific fields.

```ts
import {
	get_invalidation_targets,
	parse_webhook_request,
	WebhookVerificationError,
} from "@commera/sdk/webhooks";

export async function POST(request: Request): Promise<Response> {
	try {
		const event = await parse_webhook_request(request, {
			secret: process.env.COMMERA_WEBHOOK_SECRET!,
		});
		const targets = get_invalidation_targets(event);

		// Map targets to Next.js revalidateTag(), TanStack cache keys, or CDN purges.
		return Response.json({ received: event.id, targets });
	} catch (error) {
		if (error instanceof WebhookVerificationError) {
			return Response.json({ error: error.message }, { status: error.status });
		}
		throw error;
	}
}
```

## Error handling

Non-2xx responses and Frappe v2 errors throw `CommeraError` with `status`, `exc_type`, and optional `retry_after` (in seconds), paired with guards: `is_commera_error`, `is_not_found`, `is_unauthorized`, `is_forbidden`, `is_rate_limited`, `is_cart_changed`, and `is_checkout_price_changed`.

## License

MIT — see [LICENSE](./LICENSE).
