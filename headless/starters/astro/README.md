# Commera Astro Starter

Server-rendered headless storefront powered by Astro and [`@commera/sdk`](../../packages/sdk).

## Features

- Catalog browsing, collection pages, sorting, and search (`shop`, `products`, `collections`, and `search`).
- Product detail pages with sibling color links, variant selection, reviews, and recommendations.
- Guest server carts via `HttpOnly` cookies (`X-Commera-Cart-Token`), discount and gift card codes, and Commera-hosted checkout handoff.
- Customer accounts with PKCE OAuth (`/account/login`, `/account/authorize`, and `/account/logout`) plus guest cart adoption on sign-in.
- Signed webhook endpoint (`/api/webhooks/commera`) with tag-based server cache invalidation.

## Run locally

From the `headless/` monorepo root (builds `@commera/sdk` automatically before starting Astro):

```bash
cp starters/astro/.env.example starters/astro/.env
pnpm install
pnpm dev
```

Or run the starter package directly after building the local SDK once:

```bash
cd headless
pnpm install
pnpm --filter @commera/sdk build
cp starters/astro/.env.example starters/astro/.env
pnpm --filter @commera/astro-starter dev
```

## Production build and deployment

```bash
pnpm build
pnpm --filter @commera/astro-starter start
```

- **Build-time `COMMERA_SITE_URL`**: Astro bakes `site` and `security.allowedDomains` into the server manifest at build time from `COMMERA_SITE_URL` (loaded from the environment or `.env`). Rebuild whenever you change `COMMERA_SITE_URL`, or same-origin form POSTs on the public domain will fail with `403`.
- **Reverse proxy headers**: Forward `X-Forwarded-Proto: https` and `X-Forwarded-Host` from your TLS-terminating proxy so Astro's CSRF origin check matches the public HTTPS origin.
- **Buyer IP forwarding (`COMMERA_TRUST_PROXY`)**: Leave `COMMERA_TRUST_PROXY` unset unless the starter runs behind a trusted reverse proxy. When unset, any request carrying `X-Forwarded-For` omits `buyer_ip` so clients cannot spoof rate-limit buckets. Set `COMMERA_TRUST_PROXY=true` and `COMMERA_TRUST_PROXY_HOPS=<count>` (default `1`) behind a trusted proxy; the starter selects the trusted hop from the right of `X-Forwarded-For` (falling back to `X-Real-IP` only when `X-Forwarded-For` is absent, assuming your proxy sets one of those headers).
