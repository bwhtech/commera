# Commera — agent router

ERPNext e-commerce app: Jinja + Tailwind + Alpine storefront (`commera/`, `packages/storefront/`), Vue 3 + `frappe-ui` merchant dashboard (`dashboard/`), and plugin build kit (`packages/plugin-kit/`).

## Verification commands

- Policy & AST rules: `python3 scripts/check_repo_rules.py && python3 -m unittest scripts/test_check_repo_rules.py`
- Comment length (max 2 lines): `python3 scripts/check_comment_length.py <files>`
- Dashboard unit tests: `npm --prefix dashboard run test:unit`
- Storefront JS tests: `node --test packages/storefront/test/*.test.js`
- Dashboard build (required before browser/e2e verification): `npm --prefix dashboard run build`
- Missing Arabic translations: `bench commera check-translations` (`commera/translations/ar.csv`)

## Python packages (`commera/`)

Only `hooks.py` and `commands.py` sit at the root. Put every other module in the package of its domain, document event handlers too:

- `catalog/`: products, options, collections, categories, prices, stock, photos, reviews, the category taxonomy, and the product grid.
- `checkout/`: the cart quotation, its charges, taxes, stock checks, addresses, and payments. Change a cart only after `lock_for_edit` (`session.py`), and start a payment only through `payments.py`.
- `orders/`: placing an order, its status, shipments, returns, credit notes, and refunds. `orders/shopper_view/` shapes orders for the shopper's order pages.
- `taxes/`, `discounts/`, `gift_cards/`, `shipping/`, and `b2b/`: what their names say.
- `customers/`: the shopper's Customer, addresses, and sign-in.
- `storefront/`: private-store access, the page cache, navigation data, URLs, paging, and the product listing (`product_listing.py`). Both kinds of theme shape that one listing: `shop_themes/listing.py` for Jinja, and `builder_themes/listing.py` for Builder.
- `discovery/`: SEO tags, sitemap, product feed, `llms.txt`, Markdown pages, and social images (`og/`).
- `events/`: the outbox, delivery with retries, the producers of each event, and the webhook and push channels. A new channel is one entry in `events/channels.py`.
- `emails/`: customer emails.
- `plugins/`: what plugins declare (hooks, fields, dashboard pages, and services) and the user they run as.
- `importers/`: products from ERPNext items and from Webshop.
- `setup/`: install, migrate, onboarding, and the demo store (`setup/demo/`). `setup/migrate.py` only lists the steps in order. Each step lives in its own domain.
- `api/`: the HTTP endpoints. `api/storefront/` serves shoppers and every theme, and `api/admin/` serves staff.
- `localization/`: languages, markets, translations, and localized URLs.
- `platform/`: helpers with no domain, such as roles, store config, transactions, and version shims.

## Domain pointers (read only when touching that area)

- **Domain terms**: `GLOSSARY.md`. Use its words in code, UI text, and docs.
- **Dashboard (`dashboard/src/`)**: read `dashboard/CLAUDE.md`. Key helpers: `useAdminRead`/`useAdminAction` (`dashboard/src/data/api.js`), `createAdminCaller` (`dashboard/src/data/adminCaller.js`), `errorMessage` (`dashboard/src/data/errors.js`), `useSettingsAutosave`.
- **Analytics dashboards (`commera/commera/insights_workbook/`)**: a standard Frappe Insights workbook, optional at runtime. Edit it in Insights on a developer-mode site (each save rewrites the JSON), or edit the JSON and migrate. Charts read with the reader's permissions, so a new table needs a read right in `ADMIN_PERMISSIONS` plus a patch.
- **PR review rules & method**: `.github/review/rules.md` and `.github/review/method.md`.
- **Storefront localization & RTL themes**: `docs/themes/localization.md` (`_()`, `url()`, `switch_url()`, `commera.format.*`, logical CSS).
- **Playwright e2e devbox runbook**: `e2e/README.md`.
- **Dashboard plugin kit (`@commera/plugin-kit`)**: `packages/plugin-kit/README.md` (contract enforced at build time).
- **Builder toolbar plugin (`commera/builder_plugin/`)**: `commera/builder_plugin/README.md` (`yarn build:builder_plugin`; Builder's CSS loads after the plugin's, so editor utilities override responsive classes).
- **Currency-sign font (`commera/public/fonts/currency-signs/`)**: `commera/public/fonts/currency-signs/README.md` (U+20C1/U+20C3 only; never reuse U+FDFC).
- **Marketing website (`website/`, commera.app)**: Astro site that Netlify deploys from `develop`. Read `website/README.md` (changelog entries) and `website/DESIGN.md`; agents use `website/.agents/skills/commera-design/SKILL.md`.
- **In-app merchant AI skills (Frappe Flow runtime assets)**: `skills/commera/SKILL.md` for the data model and which skill does which job, one skill per merchant job beside it, `skills/commera-themes/SKILL.md` for themes kept in Desk, and `skills/custom-plugins/SKILL.md` for building custom plugins (tested by `commera/tests/test_flow_skill.py`).
- **Developer AI skills (`developer-skills/`)**: for people who build apps on Commera with a coding agent, starting with `developer-skills/commera-plugin-dev/SKILL.md`. Never put one in `skills/`: Flow loads every folder there into the merchant's assistant. Update them when a hook, event, SDK call, or `@commera/admin` export changes (tested by `commera/tests/test_developer_skills.py`).

## Writing style

- **Use the Oxford comma everywhere**: write "code, database, and files", not "code, database and files". This covers website copy, app text, docs, changelogs, commits, and PRs. When you edit a translated string, update its key in `commera/translations/ar.csv` too.

## Irreducible ADRs & external ops boundaries

- **Never commit plans, archives, or PR screenshots**: Track work in GitHub issues and attach screenshots in PR descriptions (`scripts/check_repo_rules.py` blocks `docs/implementation/media/`, `plans/`, `archives/`, `*-plan.md`, root PDFs/images).
- **Why Commera Discounts are not ERPNext Pricing Rules**: ERPNext's Pricing Rule matcher evaluates coupon rules before checking applied coupons — two coupon rules cause `MultiplePricingRuleConflict`, and a prioritized coupon rule cancels automatic Pricing Rules. Keep discounts in `Commera Discount` (`commera/discounts/pricing.py`).
- **Why a custom plugin is a record, not discovery**: a `Commera Custom Plugin` links to one Studio app. Listing every Studio app published as an island would leave no place for the icon, access, and hidden pages, and would show apps not meant for the dashboard.
- **Why custom plugins are a second source, not a manifest**: `commera/plugins/registry.py` reads the `manifest.json` an app's build writes. A Studio app made on the site has neither a Frappe app nor a manifest, so `commera/plugins/custom.py` adds entries of the same shape in the boot. They are read on each boot, because Studio publishes without telling Commera.
- **Payment gateways (`bwh_payments_core`)**: Connectors live in external repo `bwhtech/bwh_payments_core`, must be released to PyPI and pinned in `pyproject.toml`. Never install legacy `bwh_payments` alongside Commera (duplicate DocTypes), and never rename a gateway `label` after live use.
- **Demo site rebuild order**: Run `bench --site <site> migrate` *before* `commera.setup.demo.store.install_store_demo` (`Shop Theme` records sync on migrate, not `install-app`). `MandatoryError: [Item Group, ...]: custom_displayname` during ERPNext setup wizard is expected noise.
- **Meta analytics `/stats` external boundary**: Meta Graph `/stats` requires the pixel linked to an ad account assigned to the token's system user; dataset-only assignment reads the pixel node but never `/stats`.
- **Frappe Builder themes**: Requires `frappe/builder` develop (`builder_page_data`, `builder_agent_context`, `builder_agent_tools`); release 1.40.x ignores `builder_agent_tools`, so Bob refuses to build theme pages. Design tokens in Builder are site-wide, so prefix them with the theme slug.
