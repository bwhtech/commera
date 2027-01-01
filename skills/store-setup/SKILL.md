---
name: store-setup
description: Sets up a Commera store and gets it live - launch checklist, store name, logo, and contact details, delivery options and charges, courier accounts, taxes and GST, payment gateways such as Razorpay and Stripe, cash on delivery, guest checkout, return period, store pickup, and Google Analytics or Meta Pixel tracking. Use when the user asks what is left to do, how to go live, to add, turn off, or delete a delivery option, or to change delivery charges, tax, payment, checkout, or tracking settings.
---

# Store setup

APIs are `commera.api.admin.` + the name, called with `call_api`. Reads run at once. Each write asks the user to approve it. Delivery, payment, and publishing need the System Manager role. Without it, say who must do it.

## Is the store ready?

`home.get_home()` answers with `published` and `tasks`: products, payments, shipping, brand. Also check `has_stock`, `gst_address_missing`, and `cod_enabled`. Report what is done and what is missing, then offer to do the next one.

`home.set_storefront_published(published=1)` opens the store to everyone, 0 closes it. Do it only when the user asks to go live. Name anything still missing first. A store with no online payment can go live when cash on delivery is on.

## Store details

`settings.get_store_settings()`, `settings.save_store_settings(...)` with any of store_name, contact_email, contact_phone, working_hours, brand_logo, footer_logo, favicon. The three images take the URL of an uploaded file. Send only what changes.

## Delivery

`delivery_options.get_delivery_options()` gives `options` (what the shopper picks) and `rule_rows` (what each costs by order total).

| Task | API |
|---|---|
| Add or change an option | `delivery_options.save_delivery_option(name, values)`. `values` has title, description, delivery_time, provider, enabled, handling_fee. For your own flat prices, `provider` is the `offline_provider` you read. |
| Add or change a price step | `delivery_options.save_shipping_rule_row(name, values)`, `values` = `{"shipping_service": "<option>", "from_value": 0, "shipping_amount": 50}` |
| Remove a price step | `delivery_options.delete_shipping_rule_row(name)` |
| Turn an option on or off | `delivery_options.toggle_delivery_option(name, enabled)` |
| Delete an option and its price steps | `delivery_options.delete_delivery_option(name)`. Refused once an order used it: turn it off instead, which can be undone. |
| Check the result | `delivery_options.preview_delivery(country, subtotal)` |

- Each step runs from its `from_value` up to the next step. An amount of 0 is free. "₹50, free from ₹999" is two rows: from 0 at 50, from 999 at 0.
- Leave out `name` to add. Pass a row's `name` to change it, or a second row at the same total is refused.
- An option cannot be renamed, because orders hold its title. Make a new one and turn the old one off.
- After a change, run `preview_delivery` just below and at the free limit, and show both.

Courier accounts (`shipping.get_shipping_integrations()`) need login details. See Keys.

## Tax

`taxes.get_tax_settings()` first. Then `taxes.save_tax_settings(...)` with only what changes:

- `taxes_enabled` 1 or 0.
- `prices_include_tax`: "Yes" when the prices shoppers see already have tax in them, "No" when tax is added at checkout. It changes what every shopper pays, so ask, and show `price_basis_preview`.
- `default_tax_template` must be one of `tax_rate_options`, and `default_item_tax_template` one of `item_tax_template_options`. To make a rate, `taxes.add_tax_rate(title, rate)` with the name and percentage the user gives. It adds the rate to both lists and does not turn it on. When `needs_india_compliance` is true it is refused, because GST rates come from India Compliance.
- In India with `india_compliance_installed`, use `gstin` and `gst_address` = `{"address_line1": "", "city": "", "state": "", "pincode": ""}`. GST is then worked out from each product's HSN code. Without that app, say GST needs it.

Never choose a tax rate or say whether the user must charge tax. That is for them or their accountant.

## Payments and checkout

- `payments.get_payment_integrations()` lists each gateway: `enabled`, `missing` fields, `test_mode`, `docs_url`.
- `payments.save_payment_integration(slug, enabled, values)` turns one on or off and sets fields that are not secret. Tell the user when `test_mode` is on: no real money is taken.
- `payments.test_payment_integration(slug)` tries the saved keys with the gateway. It works only when `can_test_connection` is true. Run it after new keys are saved, and give the user the answer as it is.
- `settings.get_tab_settings(tab)` and `settings.save_tab_settings(tab, ...)`, each field beside `tab`:
  - tab `payments`: cod_enabled, cod_charge, cod_charge_applicable_below
  - tab `checkout`: allow_guest_checkout, return_period (days), guest_order_link_days

### Keys

Never ask for a key, secret, password, or token in the chat, and never put one in `values`. If the user pastes one, do not use it: tell them to replace it in the provider's dashboard.

1. Read the integration. A field with `is_secret` true is a password. Its record is `settings_doctype`, and the record's name is the same.
2. Call `request_secret(doctype, name, fieldname, reason)` for each missing secret. The user types it into a private box.
3. Save the fields that are not secret, then turn it on with `save_payment_integration` or `shipping.save_shipping_integration(slug, enabled, values)`.

If `request_secret` is refused, send the user to `/commera/settings/payments` or `/commera/settings/shipping`.

## Analytics and tracking

`analytics.get_analytics_settings()`, then `analytics.save_analytics_settings(...)` with only what changes, each field as its own argument. Both need the System Manager role.

| Tracking | Fields | Secret |
|---|---|---|
| Commera's own storefront report | enable_first_party | none |
| Google Analytics 4 | enable_ga4, ga4_measurement_id (`G-…`), ga4_property_id (digits only) | ga4_service_account_json |
| Meta Pixel | enable_facebook, fb_pixel_id (digits only) | fb_access_token |

- The measurement ID and pixel ID are not secret, so the user can type them here. For the secrets, follow Keys with `Analytics Settings` as both `doctype` and `name`.
- Ask for the ID. Never make one up.
- Do not add custom tracking scripts. They run on every shopper's page. Send the user to `/commera/settings/analytics`.

## Pickup

`settings.get_locations()`, `settings.save_store_pickup(enabled)`, `settings.save_warehouse_pickup(warehouse, allow_pickup)`, `settings.save_pickup_address(warehouse, values)`. A location needs an address before shoppers can collect there.

Settings are at `/commera/settings`.
