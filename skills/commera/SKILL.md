---
name: commera
description: Commera online store data model (products, options, sizes, prices, stock, collections, orders, customers, discounts, gift cards, and reviews) and the Commera APIs for common tasks. Use when the user asks about their store, products, prices, stock, orders, sales, discounts, gift cards, or reviews, or asks to change any of them.
---

# Commera

Commera is an online store built on ERPNext. Read this before you touch any product, price, stock, discount, or gift card record.

## Data model

```
Item (product template, has_variants=1)       name = item_template
 ├─ Style Attribute Configurator              the option axis, e.g. Colour
 └─ Style Attribute Variant                   one option, e.g. "Tee - Red": what is published and priced
     └─ sizes (Color Size Item)               size + item_code → a real size Item that is sold
```

- **Product**: an `Item` template. Its `name` is the `item_template` that the product APIs take.
- **Option**: a `Style Attribute Variant`. It has `is_published`, `route` (storefront page `/products/<route>`), `images`, and a `sizes` table. A product with no options has one option called One Size.
- **Price**: an `Item Price` on each size Item, on two price lists from Commera Settings. `default_price_list` is the regular (compare-at) price, `sale_price_list` is the sale price. The shopper pays the sale price when it is set.
- **Stock**: the `Bin` of each size Item in `Commera Settings.ecommerce_warehouse`. The low-stock level is `Item.safety_stock`.
- **Collection**: a `Commera Collection` with `title`, `route_slug` (storefront page `/products?category=<route_slug>`), and `enabled`. Its products are its `Collection Product` rows (`product` = the Style Attribute Configurator, row `idx` = display order).
- **Category**: the product's `Item.item_group`, a leaf `Item Group` under Store Collections. It is for accounting and does not change the collections.
- **Order**: a `Sales Order`. Fulfilling it submits a Delivery Note.
- **Customer**: a `Customer`. The store's private note is in `customer_details`.
- **Discount**: a `Commera Discount` (not Pricing Rule or Coupon Code). Its codes are `Commera Discount Code` rows. `status` (Active, Scheduled, Expired, Used Up, or Disabled) and `budget_left` are computed, not stored.
- **Gift card**: a `Commera Gift Card` (a stored-value liability payment instrument, never a discount). Its immutable ledger rows are `Commera Gift Card Transaction` and checkout reservations are `Commera Gift Card Hold`. Codes are hashed (`code_hash`) and encrypted (`code_secret`); read APIs return only `masked_code` and `last_characters`.
- **Gift card settings**: `Commera Gift Card Settings` (Single DocType holding enablement, ERPNext liability, promotional expense, and breakage accounts, expiry policy, and limits).
- **Review**: a `Product Review` on an option (`variant`), with `rating`, `comment`, `is_published`, and `seller_reply`.

## Rules

- **Never `create`, `update`, or `delete` an Item, Item Price, Bin, Style Attribute Variant, Style Attribute Configurator, Stock Entry, Delivery Note, Commera Discount, Commera Gift Card, Commera Gift Card Transaction, Commera Gift Card Hold, or Commera Gift Card Settings with the generic record tools.** Products span linked records, and gift cards enforce cryptographic code hashing, immutable ledger rows, balance locking, and ERPNext liability entries. A direct generic CRUD write corrupts them.
- Use the Commera APIs with `call_api` for products, prices, stock, orders, discounts, gift cards, and reports. Each one in the Read table runs without asking the user.
- Plaintext gift card codes are revealed **once** in the `gift_cards.issue_gift_card` response and are **never** exposed in read calls. Never ask for or fabricate a plaintext code from a read response.
- Use `read_records` for customers, reviews, collections, and plain order lookups (see Read).
- Every write needs the user's approval. Say what will change, with prices and quantities, before you call it.
- Money is in the store currency. Never guess a price or a quantity. Ask.
- Read at most 50 rows in one call. Page with `start` and `page_length`.

## Read

Commera APIs (`commera.api.admin.` + ...), all read-only:

| Task | API |
|---|---|
| Store overview: revenue and order stats, recent orders, stock running low, and options that need attention | `orders.get_overview()` |
| Orders | `orders.get_orders(status, search, start, page_length)`. `status` is open, unfulfilled, unpaid, fulfilled, closed, or cancelled, or empty for all. |
| One order with its lines (`items`, each with `so_detail`), payment, fulfilment stage, and `packages` (each with `id` = Delivery Note, `status`, and `lines` with `dn_detail`) | `orders.get_order(sales_order)` |
| Products | `catalog.get_products(search, collection, published, start, page_length)` |
| One product with its options, sizes, prices, stock, and recent sales | `catalog.get_product(item_template)` |
| Best sellers | `catalog.get_top_products(limit)` |
| Prices of every option and size | `catalog.get_pricing_rows(search, collection, start, page_length)` |
| Stock | `inventory.get_inventory(availability, search, start, page_length)` |
| Recent stock received | `inventory.get_stock_movements(start, page_length)` |
| Discounts | `discounts.get_discounts(tab, search, start, page_length)` |
| One discount with its performance | `discounts.get_discount(name)` |
| Gift cards, tab counts, and liability summary | `gift_cards.get_gift_cards(tab, search, start, page_length, sort_by, sort_order, customer, source, currency)`. Returns `masked_code` and `last_characters` only, never plaintext codes. |
| One gift card with its balances, recipient details, and transaction ledger | `gift_cards.get_gift_card(name)`. Returns `masked_code` only, never plaintext codes. |
| Gift card settings, accounting links, and policy limits | `gift_cards.get_gift_card_settings()` |
| Preview eligible expired or disabled gift cards for breakage recognition | `gift_cards.preview_breakage(as_of_date, gift_cards)` |
| Check progress and masked results of a bulk gift card job | `gift_cards.get_bulk_gift_card_job(job_token)` |
| Sales, inventory value, and storefront traffic by month | `analytics.get_revenue_report(months)` (excludes gift card purchases from Gross and Net Sales and includes a `gift_cards` liability summary), `analytics.get_inventory_report(months)`, `analytics.get_storefront_report(months)`. |

With `read_records`:

| Task | DocType and fields |
|---|---|
| Find a customer | `Customer` `{"customer_name": ["like", "%X%"]}`: `name`, `customer_name`, `email_id`, `mobile_no`, and `customer_details` |
| A customer's orders | `Sales Order` `{"customer": <name>, "docstatus": ["<", 2]}`: `name`, `transaction_date`, `status`, `grand_total`, and `per_delivered` |
| Reviews | `Product Review`: `name`, `variant`, `rating`, `review_title`, `comment`, `is_published`, `seller_reply`, and `creation` |
| Collections | `Commera Collection` `{"enabled": 1}`: `name`, `title`, `route_slug`, and `enabled` |

## Write

Each write needs the user's approval. APIs are `commera.api.admin.` + ...

| Task | API |
|---|---|
| Create a product | `catalog.create_product(title, category, options, price, sale_price, collections)`. `options` is up to 3 `[{"attribute": "Color", "values": ["Red", "Blue"]}, {"attribute": "Size", "values": ["S", "M"]}]` (up to 10,000 combinations; more than 50 queue in the background and return `queued: true` with `job_id`). To make only some, add `combinations`, e.g. `[["Red", "S"], ["Blue", "M"]]`. Leave out options for a One Size product. |
| Rename, describe, disable, or recollect | `catalog.update_product(item_template, title, category, description, disabled, collections)`. `collections` (collection names) replaces all of them. |
| Add or remove options and sizes | `catalog.save_product_options(item_template, add, remove)`, each `[{"option": "Red", "size": "M"}]` (more than 50 added or removed variants queue in the background and return `queued: true` with `job_id`) |
| Publish or unpublish a product | `catalog.set_product_published(item_template, publish=1)`. Options that are not ready are skipped and listed. |
| Publish or unpublish one option | `catalog.set_variant_published(style_attribute_variant, publish=1)` |
| Price every size of an option | `catalog.set_variant_price(style_attribute_variant, default_rate, sale_rate)` |
| Price sizes one by one | `catalog.save_product_prices(style_attribute_variant, size_prices=[{"item_code", "default_rate", "sale_rate"}])` |
| Low-stock level | `catalog.set_restock_level(item_template, level, item_codes)`. Leave out `item_codes` to set every size. |
| Receive stock | `inventory.receive_stock(received_quantities={item_code: qty})` |
| Correct stock counts | `inventory.set_stock(counts=[{"item_code", "quantity", "expected_quantity"}])`. `quantity` is the new on-hand count, `expected_quantity` the count you just read. All or none are saved. |
| Collections | `catalog.create_collection(title)`, `catalog.add_products_to_collection(item_templates, collection)`, `catalog.remove_products_from_collection(item_templates, collection)` |
| Delete a product | `catalog.delete_product(item_template)`. Only works when it was never sold or stocked. Otherwise disable it. |
| Fulfil a whole order | `orders.fulfil_order(sales_order)` ships everything still outstanding |
| Fulfil part of an order | `fulfilment.fulfil_items(sales_order, items)` ships the picked lines now. `fulfilment.mark_processing(sales_order, items)` packs them into a new package to ship later. `items` is `[{"so_detail": ..., "qty": 1}]` from `get_order`; leave it out for every unshipped line. |
| Split, hold, or track a package | `fulfilment.split_package(sales_order, delivery_note, items)` moves `[{"dn_detail": ..., "qty": 1}]` into a new package. `fulfilment.hold_package(sales_order, delivery_note, reason, note)`, with `reason` Waiting for stock, Address needs checking, Customer asked to wait, Courier pickup delayed, or Other. `fulfilment.set_package_tracking(sales_order, delivery_note, courier, number, url, notify)` |
| Mark a package delivered | `fulfilment.mark_package_delivered(sales_order, delivery_note, collected, amount)`. `collected` is cash or upi for cash on delivery, else leave it out. |
| Discount | `discounts.save_discount(discount)` with the shape `get_discount` returns (no `name` to create). `discounts.create_codes(name, count, prefix)` for unique codes. |
| Issue a manual gift card | `gift_cards.issue_gift_card(initial_value, currency, code, customer, purchaser_email, expires_on, note, send_to_recipient, recipient_name, recipient_email, recipient_message, send_on)`. Reveals the plaintext `code` once in the response. |
| Update gift card metadata or unsent recipient details | `gift_cards.update_gift_card(name, expires_on, customer, note, send_to_recipient, recipient_name, recipient_email, recipient_message, send_on)` |
| Credit or debit a gift card balance | `gift_cards.credit_gift_card(name, amount, note, idempotency_key)`, `gift_cards.debit_gift_card(name, amount, note, idempotency_key)` |
| Temporarily freeze or restore a gift card | `gift_cards.freeze_gift_card(name, reason)`, `gift_cards.unfreeze_gift_card(name)` |
| Permanently disable a gift card | `gift_cards.disable_gift_card(name, reason, recognize_breakage)`. Irreversible; set `recognize_breakage=1` to book remaining balance to breakage income. |
| Resend a gift card email | `gift_cards.resend_notification(name, target)` where `target` is `"recipient"` or `"customer"`. |
| Create a gift card product | `gift_cards.create_gift_card_product(title, denominations, category, collections, description, expiry_days, template_suffix, publish)`. Creates a non-stock, tax-exempt gift card product mapped to Gift Card Liability. |
| Bulk issue or CSV-import gift cards | `gift_cards.bulk_issue_gift_cards(mode, count, initial_value, currency, code_prefix, expires_on, note, post_gl, offset_account, csv_content, run_in_background, request_key)`. `mode` is `"generate"` or `"import"`; batches over 50 queue in the background and return `job_token`. Send a new unique `request_key` for each batch, and send the same key and values again when you retry: the retry returns the first batch and issues no more cards. |
| Download the CSV of a generated batch | `gift_cards.download_bulk_gift_card_csv(download_token)`. Returns the plaintext codes. The user who made the batch can repeat the download for 1 hour, or until the codes are cleared. |
| Clear the codes of a generated batch | `gift_cards.confirm_bulk_gift_card_csv_download(download_token)`. Permanently clears the plaintext codes. Call it only after the user confirms that they saved the CSV. A repeated call is safe. |
| Recognize breakage on expired or disabled gift cards | `gift_cards.recognize_breakage(gift_cards, as_of_date, note)`. Posts a Journal Entry debiting Gift Card Liability and crediting Breakage Income, and zeroes remaining balances. |
| Update gift card settings | `gift_cards.save_gift_card_settings(enabled, liability_account, promotional_expense_account, breakage_income_account, tax_exempt_item_tax_template, default_expiry_policy, default_expiry_value, default_expiry_unit, max_issue_amount, max_cards_per_order, allow_gift_card_purchase_with_gift_card, allow_targeted_discounts_on_gift_cards, post_gl_on_manual_issue, enable_public_balance_checker)` |
| Review | `reviews.set_published(name, published)`, `reviews.save_reply(name, reply)` |
| Customer note | `customers.save_customer_note(customer, note)` |

To change a product, read it with `get_product` first. Each item in `variants` is an option: its `name` is the `style_attribute_variant` the write APIs take, and each of its `sizes` has the `item_code`, `default_rate`, `sale_rate`, and `stock`.

## Common requests

- **How is the store doing**: `get_overview`. For a month-by-month trend, `get_revenue_report`.
- **What is low on stock**: `get_inventory(availability="low")`. Suggest a quantity to receive, and receive it only after the user agrees.
- **Put X on sale**: find X with `get_products(search=X)`, read it with `get_product`, then `set_variant_price` with a `sale_rate` below the `default_rate` on each option.
- **Make a 10% code**: `save_discount` with `title`, `discount_type` "Amount Off Products", `method` "Code", `value_type` "Percentage", `value` 10, `enabled` 1, and the `code`. Read an existing discount with `get_discount` to copy the field names.
- **Issue a gift card or check liability**: read `gift_cards.get_gift_cards()` for balances and liability, or `gift_cards.issue_gift_card(initial_value=..., customer=..., note=...)` after approval. Share the returned plaintext `code` once, because later reads only expose `masked_code`.

## Links

Link each record you mention. The dashboard is at `/commera`:

- Product: `/commera/products/<item_template>`
- Order: `/commera/orders/<sales_order>`
- Customer: `/commera/customers/<customer>`
- Discount: `/commera/discounts/<name>`
- Gift card: `/commera/gift-cards/<name>` (list: `/commera/gift-cards`, settings: `/commera/settings/gift-cards`)
- Review: `/commera/reviews/<name>`
- Collections, inventory, and pricing: `/commera/collections`, `/commera/inventory`, and `/commera/pricing`
