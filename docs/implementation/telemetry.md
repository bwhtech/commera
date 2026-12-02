# Telemetry

Commera sends anonymous usage events to Pulse, the Frappe telemetry service. This file is the only definition of an event. A new event or property goes into this file in the same PR as the code.

## When Commera sends data

Commera has no setting of its own. It uses the Frappe rule in `frappe/utils/telemetry/pulse/client.py:is_enabled`. Events are sent only when all of these are true:

1. The site config has a `pulse_api_key`. Frappe Cloud sets it. A self-hosted site does not have it, so it sends nothing.
2. Developer mode is off, or `pulse_force_enabled` is set.
3. **Allow Sending Usage Data for Improving Applications** is on in System Settings.

## How an event travels

1. Code calls `commera.telemetry.capture`. It adds the shared properties and waits for the database commit, so a rolled-back write sends nothing.
2. Frappe puts the event in a Redis queue on the site.
3. The Frappe scheduler job `send_queued_events` posts the queue to Pulse every 15 minutes.

To see events on a local site, set `pulse_api_key` (any value) and `pulse_force_enabled: 1` in site config, do the action, then run this in `bench console`:

```python
from frappe.utils.telemetry.pulse.queue import EventQueue
[frappe.parse_json(raw.decode()) for raw in frappe.cache.lrange(EventQueue().queue, 0, -1)]
```

Do not use `EventQueue().get_events()`. It reads the list with `lindex`, which `frappe.cache` does not prefix with the site, so it always returns an empty list. Events that are `active_site` or have an `interval` are sent once per user per day; delete the `pulse-client:last_sent:*` keys to send one again.

## Rules

- The name is `<object>_<verb>`, past tense, snake_case. Variation goes in properties, not in the name: `provider_enabled {kind: payment}`, not `payment_provider_enabled`.
- Property keys are flat. Values are enums, booleans or buckets.
- Never send product names, store names, customer names, emails, addresses, order IDs, prices or amounts. Count them, do not name them.
- Commera never passes a user. Frappe replaces the user with an anonymous ID.
- Facts about the site come from the daily scan, not from a request.

### Properties on every event

| Property | Value |
|---|---|
| `app_version` | `commera.__version__` |
| `entry` | Where the action started: `dashboard`, `desk`, `storefront`, `api`, `import` or `system` |

Pulse adds the site, the anonymous user, the team and the time.

## Questions

Each event answers one of these questions. An event that answers no question is not sent.

| # | Question | Read from |
|---|---|---|
| 1 | How many stores use Commera, and how many are active each week | `active_site` |
| 2 | Where do owners stop during store setup, how long does it take, and do stores that already ran ERPNext set up differently | `onboarding_step_completed` |
| 3 | Which payment and shipping providers do stores turn on | `provider_enabled` |
| 4 | How do stores fill their catalogue: by hand, with options, from samples or by import | `product_created`, `sample_products_loaded`, `products_imported` |
| 5 | Do stores take orders, and how do shoppers pay | `order_received` |
| 6 | Which themes do stores go live with, and do they change or build their own | `theme_activated`, `theme_created`, `theme_edited` |
| 7 | How big do stores grow, how often do they sell, and how long do they stay | `site_profile` |
| 8 | Which providers, plugins and themes does a store use on a given day, not only when it turns them on | `site_profile` |

## Events

| Event | When it is sent | Properties | Question |
|---|---|---|---|
| `active_site` | A signed-in user opens the dashboard at `/commera`. One per user per day. | shared only | 1 |
| `onboarding_step_completed` | The owner saves an onboarding step: `save_profile`, `start_store_setup`, `complete_onboarding`. | `step`: `you`, `store`, `done`. `had_erpnext`: the store sells for a company that existed before Commera set it up. `duration_bucket`: time since the owner first opened onboarding, `<1m`, `1-5m`, `5-15m`, `15-60m`, `1h+` or `unknown` | 2 |
| `provider_enabled` | A payment or shipping provider is saved as on, and it was off before. | `kind`: `payment` or `shipping`. `provider`: the provider slug when Commera ships it, else `other` | 3 |
| `product_created` | A product is added from the dashboard with `create_product`. Imports and samples do not send it. | `source`: `manual` or `options` | 4 |
| `sample_products_loaded` | The owner loads the sample products. One per load. | shared only | 4 |
| `products_imported` | A CSV import or an ERPNext item import finishes. | `source`: `csv` or `erpnext`. `count_bucket`: products created, `0`, `1`, `2-5`, `6-20`, `21-100`, `101+` | 4 |
| `order_received` | A storefront order is placed, paid online or cash on delivery. | `payment_mode`: the gateway slug when Commera ships it, `cod`, else `other` | 5 |
| `theme_activated` | The live storefront theme is switched to a different theme. | `theme`: the theme name when Commera ships it, else `custom`; `previous_theme`: the same for the theme it replaced; `first_switch`: true the first time the store switches theme | 6 |
| `theme_created` | A Builder theme is created. | shared only | 6 |
| `theme_edited` | A theme's settings are saved, its page layout is published in the theme editor, or its Builder pages are published. One per user per day. | `theme`: as for `theme_activated` | 6 |
| `site_profile` | The daily scheduler job `commera.telemetry_scan.send_site_profile`. One per site per day. | See below | 7, 8 |

### site_profile properties

A part that fails to read is sent as zero, empty or `null`.

| Property | Value |
|---|---|
| `orders_last_1d`, `orders_last_30d` | Storefront orders (`order_type` Shopping Cart, not cancelled) created in the last 24 hours and 30 days, as a count bucket |
| `first_order_days_ago`, `last_order_days_ago` | Days since the first and the last storefront order, or `null` |
| `products`, `products_published` | Products as the dashboard lists them, sample products left out, and the ones with a published option, as count buckets |
| `first_product_days_ago` | Days since the first product was created, or `null` |
| `core_plugins` | The plugins Commera ships that are on, as app names |
| `other_plugins` | Number of other plugin apps. Never their names |
| `active_theme` | As `theme` on `theme_activated`, or `null` |
| `custom_themes` | Themes that are not standard, as a count bucket |
| `payment_providers_enabled`, `shipping_providers_enabled` | Provider slugs that are on, as for `provider_enabled` |
| `days_since_setup` | Days since the store's company was created, or `null` |
| `storefront_published` | The storefront is open to shoppers |
| `markets`, `languages` | Number of markets (the primary market counts as one) and storefront languages |
