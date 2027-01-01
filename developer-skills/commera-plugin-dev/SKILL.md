---
name: commera-plugin-dev
description: Builds and changes Commera plugins, which are Frappe apps that extend a Commera store with dashboard pages, order, product, and customer cards and actions, settings tabs, checkout rules and fees, order event handlers, and storefront blocks. Use when creating a plugin app, running bench commera init or bench commera add, using commera_hooks, commera_events, commera.sdk, or @commera/admin, or fixing a plugin that does not build or show.
---

# Commera plugin development

A Commera plugin is a Frappe app that lists `commera` in `required_apps`. Python goes in the app as usual. Vue files for the dashboard go in a `commera/` folder at the app root, beside the Python package.

Never edit files in `apps/commera`. When a plugin needs something Commera does not offer, tell the user what is missing.

## Choose the parts

| The plugin must | Use | Read |
|---|---|---|
| React after an order, refund, shipment, or product change | An event handler in `commera_events` | [backend.md](references/backend.md) |
| Refuse a cart or a discount code, add a fee, change delivery options, hide a payment method | A checkout hook in `commera_hooks` | [backend.md](references/backend.md) |
| Read orders, items, or the cart, or record a shipment | `commera.sdk` | [backend.md](references/backend.md) |
| Show something to staff in `/commera` | A placement: page, card, action, settings tab, or command | [dashboard.md](references/dashboard.md) |
| Show something to shoppers | A storefront block, script, or stylesheet | [storefront.md](references/storefront.md) |

Read the reference for each part you use before you write its code. Agree on the parts with the user first.

## Source of truth

The installed Commera decides what works. When this skill and the code disagree, follow the code.

- `apps/commera/packages/plugin-kit/README.md`: every placement, its fields, and what fails the build
- `apps/commera/dashboard/src/plugin-api/index.js`: every export of `@commera/admin`
- `apps/commera/commera/sdk/`: the Python SDK, with return shapes in `types.py`
- The docs, as Markdown: `https://docs.bwh.tech/commera/llms.txt` lists every page
- A finished plugin: `https://github.com/bwhtech/commera_buy_links`

## Create the app

1. In the bench folder, run `bench new-app <app>`. The title also names the module folder, so do not give a Python file the same name as the title.
2. Install it: `bench --site <site> install-app <app>`.
3. In `apps/<app>`, run `bench commera init`. It must run inside the app's folder. It sets `required_apps`, `commera_api_version`, and `commera_plugin_title` in `hooks.py`, and adds the Vue build with a starter page.
4. Add each placement: `bench commera add <kind> <name>`. The kinds are `page`, `order-card`, `product-card`, `customer-card`, `order-action`, `product-action`, `customer-action`, `settings` (no name), and `command`. `page` takes `--detail` for a view of one record.
5. Delete the starter page in `commera/pages/` and `get_summary` in `api.py` when you have your own page.
6. Commit `yarn.lock`. Bench installs with a frozen lockfile.

## Rules

- **Check permission in every whitelisted method.** `requires` and `condition` only hide an entry. Anyone who is logged in can still call the method.
- **Take prices, totals, and rates from the server**, never from the request.
- **Import only `commera.sdk` from Commera.** Every other Commera module can change in any release.
- **Start each Custom Field with the app's name**, such as `my_app_status`. The SDK refuses to read or save other fields.
- **Start each dotted path in `hooks.py` and in a `plugin` block with your own app's name.**
- **Make each event handler safe to run twice.** Commera can deliver an event again.
- **Keep checkout hooks fast and free of writes.** They run while the shopper waits, and one that raises stops every checkout.
- **Mark writes `@frappe.whitelist(methods=["POST"])`.** Frappe rolls back a GET request.

## Run it

- **While you work:** turn on `developer_mode`, run `yarn dev` in `apps/commera/dashboard`, and open `http://<site>:8080/commera`. A saved `.vue` file updates in place.
- **To see why a build fails:** run `yarn build` in the app's folder. `bench build` hides the message behind a traceback.
- **For production:** run `bench build --app <app>`, then `bench build --app commera` when you used a CSS class the dashboard did not have.
- **After a change to `hooks.py`:** run `bench --site <site> clear-cache` and restart the bench. Run `bench --site <site> migrate` too: it warns about unknown hook names and wrong field prefixes.

## When an entry does not show

1. Open Settings > Plugins, then the plugin. A refused entry shows its reason there.
2. Open `/assets/<app>/commera/manifest.json`. The entry must be in it. If it is not, the build did not run or failed.
3. Check `requires` and `condition` for this user. A condition that raises counts as false and writes an Error Log.
4. For "Built for Commera API", rebuild the plugin with the installed Commera.

## Before you say it is done

- `yarn build` passes with no "classes not in the dashboard's stylesheet" warning left.
- Tests call each whitelisted method as a user with the plugin's role, and as one without it.
- Each event handler has a test that calls it twice with the same event.
- You opened each screen in light and dark mode, and at phone width. If you could not, say so.
