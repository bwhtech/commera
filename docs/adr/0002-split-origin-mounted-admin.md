---
status: accepted
---

# Split-origin routing with mounted admin under `/s/<slug>/`

Merchant administration runs on the Control plane origin under `/s/<slug>/` (`<host>/s/<slug>/commera` for the Commera dashboard and `<host>/s/<slug>/builder` for Frappe Builder), while each Storefront runs on its own origin (`<slug>.<domain>` and custom domains). The edge proxy strips `/s/<slug>`, rewrites `Host` to the Store's immutable internal Site name, injects `X-Commera-Mount` and `X-FP-Mount` (clearing any client-supplied copies), scopes tenant session cookies to `/s/<slug>`, and proxies `<mount>/socket.io`.

## Considered Options

- **Subdomain-for-everything (`<slug>.<domain>/commera`)**: Simpler proxy with no SPA mount shim, but forces per-Store logins, breaks single-origin Store switching and Control plane settings calls, and puts merchant sessions on the same origin as Storefront scripts and custom themes.
- **Root-level mount (`<host>/<slug>/...`)**: Shorter URLs, but requires maintaining a permanent reserved-slug blocklist against every Control plane route (`/login`, `/signup`, `/stores`, `/open`, `/api`, `/assets`).

## Consequences

- Storefront scripts, Builder blocks, and Shopper sessions can never access Control plane cookies or other Stores' browser storage.
- The Commera dashboard shell must rewrite root-relative same-origin requests (`/api/...`, `/files/...`, `/private/files/...`) through the mount prefix, keep unwrapped `appFetch` for Control plane calls, and namespace browser storage (`localStorage`, `sessionStorage`, `IndexedDB`, and `BroadcastChannel`) per `<site>:<user>`.
- Renaming a Store's Slug changes its URL mount and Storefront subdomain while keeping its internal Site name and database immutable.
