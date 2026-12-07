# Headless storefront API

`commera.api.storefront` serves the catalogue and the server cart to a storefront that runs on its own server, such as a Next.js app. Commera stays the owner of prices, stock, discounts, checkout, payments and customer accounts. The Jinja storefront does not use this API.

## One layer for every surface

The API is a thin layer over `commera.sdk`. It reads the request, calls the SDK, and answers HTTP 404 where the SDK returns None. Plugins call the same functions, so a plugin and a headless storefront see the same product, prices and cart.

| SDK function | Storefront API | Plugins | Jinja storefront |
| --- | --- | --- | --- |
| `catalog.list_products`, `catalog.get_product` | `products.get_products`, `products.get_product` | Yes | Not yet: the pages read `commera.utils` and `commera.product_detail`, which the SDK also uses |
| `catalog.list_collections`, `catalog.get_collection` | `collections.*` | Yes | Not yet |
| `shop.get_shop`, `shop.get_page`, `shop.get_sitemap` | `shop.*` | Yes | Not yet |
| `cart.get_priced_cart`, `add_lines`, `update_lines`, `remove_lines`, discount codes | `cart.*` | Yes | `commera.api.server_cart` |
| `catalog.get_items` | None | Yes | None |
| `account.get_profile`, `update_profile`, addresses, `list_orders`, `get_order` | `account.*` | Yes | Not yet: the account pages read `commera.utils` and `commera.www.account` |

The shapes are typed in `commera.sdk.types`: `ProductPage`, `ProductCard`, `Product`, `ProductVariant`, `Collection`, `Shop`, `MenuItem`, `ContentPage`, `Sitemap`, `PricedCart`, `CustomerProfile`, `CustomerAddress`, `ShopperOrder` and `ShopperOrderPage`. Each priced cart line has its `product` (handle, title, size and image). A menu item gives a link `type` and `target`, and the storefront API adds the headless path in `url`, with the language prefix.

Charges in cart, checkout and order results have `description` and `amount`. The optional `included` flag is `true` for included tax. Other taxes and plugin fees omit it. An omitted flag means the charge adds to the price. Do not add included tax again.

A priced cart returns optional `items_total` and `taxes` together when it has inclusive tax. Otherwise, it omits both keys. `items_total` includes inclusive tax before order discounts. The cart's `total` includes inclusive tax. Checkout adds shipping and exclusive tax. Checkout summaries always return `items_total` and `taxes`.

These optional fields use `NotRequired` in `commera.sdk.types`.

Plugin hooks run for headless carts too. `validate_discount_code` runs when a code is applied. `validate_cart`, `cart_fees`, `delivery_options` and `payment_methods` run on the Commera checkout, which a headless cart reaches through the hand-off.

```python
from commera.sdk import catalog, shop

page = catalog.list_products(collection="brake-system", sort="price_low", page_size=12)
product = catalog.get_product("brake-pads-black")  # None when it is not published
menu = shop.get_shop()["menu"]  # [{"title", "type": "collection", "target": "brake-system", "items"}]
```

## How it fits together

```mermaid
sequenceDiagram
  participant B as Shopper browser
  participant N as Storefront server
  participant C as Commera
  B->>N: GET /products/brake-pads-black
  N->>C: products.get_product (cached on N)
  B->>N: POST /api/cart (add)
  N->>C: cart.add_lines, X-Commera-Cart-Token
  B->>N: POST /api/cart (checkout)
  N->>C: cart.get_checkout_url
  C-->>N: single-use path, valid 5 minutes
  B->>C: GET cart.open_checkout?code=...
  C-->>B: redirect to /storefront-cart, which POSTs the code
  B->>C: POST cart.claim_checkout_cart
  C-->>B: commera_guest_cart cookie, redirect to the checkout
```

## Methods

The catalogue and cart methods allow guests. The [account methods](#account-methods) and `cart.adopt_cart` need a signed-in shopper. Reads are GET, writes are POST, and each method has its own rate limit. Call a method at `/api/v2/method/commera.api.storefront.<method>`. The answer is in `data`, and an error is in `errors[0]` with its `type` and `message`.

| Method | Returns |
| --- | --- |
| `products.get_products` | One page of product cards with the facets of the whole result. Each brand, colour and size facet value has its product count, as `{"value": "K&N", "count": 3}`. The other selected filters narrow each count, but the facet's own filter does not. `price` is the `min` and `max` sale price and the `currency` they are in. Filters: `collection`, `query`, `brands`, `colors`, `sizes`, `min_price`, `max_price`, `on_sale`. `sort` is `default`, `price_low`, `price_high`, `name`, `new_arrival` or `discount`. |
| `products.get_product` | One product: images, the colour option with sibling handles and stock, the size option, and one variant for each size with its price, list price and stock. |
| `collections.get_collections`, `collections.get_collection` | Enabled menu tabs (top-level Ecommerce Categories), by route slug. The `title`, the `description`, and the `seo` title and description are in the request language. `seo.custom_title` is true when the merchant set the meta title, as on a product. |
| `shop.get_shop` | Store name and description, currency, logo, the menu from Ecommerce Category, the footer, and the resolved `localization`. The store name and description, menu labels, and footer section titles and link labels are in the request language. Link targets and URLs stay as the merchant entered them. |
| `shop.get_localization` | The resolved `localization`: `language`, `default_language`, `available_languages` (the published languages, default first), `root_prefix` and `prefix_codes` (the code of every configured language, published or not, and every market prefix such as `ar-ae`, which `url()` strips as a prefix). Each language has `code`, `name`, `endonym` and `direction`. |
| `translations.get_translations` | `{source: translation}` of the UI strings in `lang`, a published language: Frappe's translations with the merchant's Translation overrides. It holds no record content, such as product titles. Send `v`, the page's `translations_version`, so a changed dictionary gets a new URL. The browser may cache the answer for one year. |
| `shop.get_page`, `shop.list_pages` | One published Shop Web Page by its route, or a link to each published page, sorted by title and then handle. The `title` is the page title. The `title`, `body_html`, and the `seo` title and description are in the request language. `seo.title` is the meta title, or else the page title. `seo.custom_title` is true when the merchant set the meta title, as on a collection. `body_html` is sanitized HTML. The `title` and `seo` values are plain text, so escape them where you render them. The handle stays the same in every language. |
| `shop.get_sitemap` | Handles and change dates of indexable products, collections and pages. A page holds as many handles of each kind as the "Sitemap URLs Per Page" setting in Commera Settings. Without arguments, it returns page 1 of each kind. Set `kind` to `products`, `collections` or `pages`, and `page` to get one kind and one page. `total` gives the number of handles of each returned kind, and `page_size` gives the page size. |
| `cart.get_cart`, `cart.add_lines`, `cart.update_lines`, `cart.remove_lines` | The priced server cart. Each line has the product handle, size and image. |
| `cart.add_discount_code`, `cart.remove_discount_code` | The priced cart, with a reason for each code that takes nothing off. |
| `cart.adopt_cart` | Signed in only. Moves the guest cart of the `X-Commera-Cart-Token` header into the account cart and returns the priced cart. |
| `cart.get_checkout_url` | `{"path": "/api/v2/method/commera.api.storefront.cart.open_checkout?code=..."}` |

A missing or unpublished record returns HTTP 404. A product is one Style Attribute Variant: its `route` is the handle, sibling colours of the same configurator are the colour option, and its sizes are the variants. Options that only hold the fallback axis ("Title" or "One Size") are left out.

Product text comes back in the request language. Use `name` and `title` only as display labels. To pick a variant, match an option value's `value` against a variant's `size`. Both stay the same in every language. Send the variant `id` as the cart line's item code.

## Language

Send `_lang` with a language code to get text, menu and footer links in that language. Send it only for a language other than the default. Without `_lang`, or with a language that is not published, the API uses the default language. It does not use the shopper's cookie, browser or account language. The response of `shop.get_shop` and `shop.get_localization` gives the language that the API used in `localization`.

Menu and footer `url` values carry the language prefix: none for the default language, `/<code>` for the others, such as `/ar/collections/brakes`. Links to other sites stay as they are. Use the same prefixes for the storefront's own pages.

In the browser, `commera.t(text, ...args)` gives a UI string in the page's language. `{0}`, `{1}` take `args`, as in Frappe's `__()`. A page loads the dictionary once. An English page without merchant overrides has no `translations_version` and fetches no dictionary, so `t()` gives the source text.

## The cart token

The storefront server keeps a random token of 32 to 128 letters, digits, `-` or `_`, and sends it with each call:

```sh
curl -X POST "$COMMERA/api/v2/method/commera.api.storefront.cart.add_lines" \
  -H "X-Commera-Cart-Token: $TOKEN" -H "Content-Type: application/json" \
  -d '{"lines": [{"item_code": "BRAKE-PADS-BLA-Medium", "qty": 1}]}'
```

Commera stores the hash of the token as the guest cart key, the same as for the `commera_guest_cart` cookie, so discounts, stock caps, abandoned-cart cleanup and checkout work unchanged. `add_lines` refuses an item that no published product sells.

Guest methods are rate-limited by IP address. Frappe reads the first address in `X-Forwarded-For`, so the storefront server must send the shopper's IP there. Otherwise all shoppers share the server's limit.

## Checkout hand-off

`get_checkout_url` stores a random code in Redis. A guest code holds the cart token and lives five minutes. An account code holds the user and lives fifteen minutes, so the browser has time to sign in. `open_checkout` is a GET and changes nothing, so a link preview or a prefetch cannot use the code up:

- Guest cart, guest browser: it redirects to `/storefront-cart`, whose form POSTs the code to `cart.claim_checkout_cart` by itself (a button when JavaScript is off). That POST moves the cart to a new random token, sets the `commera_guest_cart` cookie to that token and redirects to the checkout. The storefront's token no longer reaches the cart.
- Guest cart, signed-in browser: `/storefront-cart` asks the shopper to confirm. The confirm POSTs to `cart.adopt_checkout_cart`, which merges the storefront cart into the account cart, as sign-in does.
- Signed-in shopper, browser signed in as the same user: it redirects to the checkout of the account cart.
- Signed-in shopper, any other browser: it redirects to `/storefront-login?prompt=login&redirect-to=<the open_checkout link>`. After sign-in, the browser opens the same link again. The checkout code never signs a browser in.
- A used or expired code redirects to the cart.

The code is used once, by the first browser that can use it.

The `open_checkout` link carries the `_lang` of the `get_checkout_url` call. In a secondary market, it also carries `_country`. Each page after it opens under the market's prefix, such as `/en-ae/storefront-cart` and `/en-ae/cart/checkout`, so the checkout prices the cart in the market of the storefront.

After this, the shopper is on the Commera site. Payment, order confirmation and the account pages are Commera's.

## Customer accounts

A shopper signs in to the storefront with Commera's OTP sign-in and Frappe's OAuth2 provider. The storefront gets an access token and sends it to Commera as `Authorization: Bearer <access_token>`. Frappe sets the user from the token. It does not make a session.

### OAuth setup

In **Commera Settings > Storefront Apps > Headless Storefront**, set **Headless Storefront URL**, for example `https://shop.example.com`, and save. Commera creates or updates the OAuth Client in **Headless OAuth Client** with these values:

| Field | Value |
| --- | --- |
| App Name | `Commera Storefront` |
| Redirect URIs, Default Redirect URI | `<url>/account/authorize` |
| Scopes | `openid all` |
| Grant Type, Response Type | `Authorization Code`, `Code` |
| Skip Authorization | Yes |
| Allowed Roles | `Customer` |
| Token Endpoint Auth Method | `Client Secret Post` |

Frappe's OAuth2 provider has no scope for a set of methods, so the access token can call any method the shopper can.

Give the Client ID and Client Secret of that OAuth Client to the storefront server. Keep the secret on the server. When you clear the URL, Commera keeps the OAuth Client.

### Sign-in flow

```mermaid
sequenceDiagram
  participant B as Shopper browser
  participant N as Storefront server
  participant C as Commera
  B->>N: GET /account/login
  N-->>B: redirect to C /storefront-login?redirect-to=<authorize path>
  B->>C: email, then OTP (signup.send_checkout_otp, verify_checkout_otp)
  C-->>B: Commera session, redirect to oauth2.authorize
  C-->>B: redirect to N /account/authorize?code=...&state=...
  B->>N: GET /account/authorize?code=...
  N->>C: POST oauth2.get_token (code, code_verifier, client secret)
  C-->>N: access_token, refresh_token, expires_in
  N->>C: account.*, cart.* with Authorization: Bearer
```

The storefront sends the browser to `/storefront-login?redirect-to=<path>`. The path is `/api/method/frappe.integrations.oauth2.authorize` with `client_id`, `response_type=code`, `scope=openid all`, `redirect_uri`, `state`, `code_challenge` and `code_challenge_method=S256`. URL-encode the path. `redirect-to` must be a path on the Commera site; any other value goes to `/`. A browser that is signed in already goes to the path at once. `prompt=login` shows the sign-in form to a signed-in browser too. The OTP sign-in creates the account when the email has none.

The storefront exchanges the code at `frappe.integrations.oauth2.get_token` with a form POST: `grant_type=authorization_code`, `code`, `redirect_uri`, `client_id`, `client_secret` and `code_verifier`. It refreshes with `grant_type=refresh_token`. At sign-out it calls `frappe.integrations.oauth2.revoke_token` with the refresh token. An invalid, expired or revoked token gets HTTP 401.

After sign-in, the storefront calls `cart.adopt_cart` once with the Bearer token and the guest cart token, then drops the guest cart token. Each later cart call sends only the Bearer token, so it acts on the account cart.

### Account methods

All account methods are in `commera.api.storefront.account`, need a signed-in shopper and are rate-limited for each user. A call without a valid token gets HTTP 401 or 403.

| Method | Parameters | Returns |
| --- | --- | --- |
| `get_profile` (GET) | None | `CustomerProfile` |
| `update_profile` (POST) | `first_name`, `last_name`, `phone`. A missing value is left as it is. | `CustomerProfile` |
| `list_addresses` (GET) | None | A list of `CustomerAddress` of the shopper's Customer |
| `save_address` (POST) | `address`: a `CustomerAddress` object. With `name`, it changes that address. Without `name`, it adds one. | `CustomerAddress` |
| `delete_address` (POST) | `name` | Nothing |
| `list_orders` (GET) | `page` (1), `page_size` (10, at most 50) | `{"orders", "total", "page", "page_size"}`, newest first |
| `get_order` (GET) | `name` | `ShopperOrder` |

```json
{"email": "asha@example.com", "first_name": "Asha", "last_name": "Menon", "full_name": "Asha Menon", "phone": "9876543210"}
```

```json
{"name": "Asha Menon-Shipping", "address_title": "Asha Menon", "address_type": "Shipping", "address_line1": "12 Harbour Road", "address_line2": null, "city": "Kochi", "state": null, "pincode": null, "country": "India", "phone": "9876543210", "email_id": null, "is_primary_address": false, "is_shipping_address": false, "plugin_fields": {}}
```

`plugin_fields` holds the Address fields that installed Commera plugins own (named `<app>_...`), as on the cart and orders. `save_address` sets them from `plugin_fields`, and refuses a field no installed plugin owns. Checkout saves the plugin fields its address form sends.

`ShopperOrder` is the SDK `Order` without the staff `tags`. A shopper can change or delete only an address that they made. An address from a guest checkout shows in the list, but a change to it gets HTTP 404. An order of another shopper, or an order that does not exist, gets HTTP 404.

### Which orders a shopper sees

`list_orders` and `get_order` show:

- Orders that the shopper placed while signed in.
- Guest orders whose contact email is the shopper's email. A guest order is an order made from a guest cart. The OTP sign-in proved that the shopper owns the email.

An order that a signed-in account placed with the shopper's email is not the shopper's.

## Cache refresh

The storefront caches catalogue reads. Frappe **Webhook** records with **Enable Security** sign each request with `X-Frappe-Webhook-Signature`, so the storefront can expire the cache of the changed record. The storefront README lists the doctypes and request bodies.

## Markets

A market (doctype **Commera Market**) is a group of countries with its own languages. A secondary market serves each language and country at `/<language>-<country>/`, for example `/ar-ae/`. Send `_country` to the API to pick the market of a country. Other countries get the primary market, which is the store itself.

Rules:

- A country belongs to one market only. A unique index on the country column of **Commera Market Country** enforces this, also when two saves run at the same time.
- A market language must be a base language (`pt`, `ar`) or a base language with a script (`zh-Hans`). It cannot name a region (`pt-BR`, `zh-TW`, `en-US`), because the market countries set the region.
- The hreflang of a market URL is `<language>-<COUNTRY>`, or `<language>-<Script>-<COUNTRY>` for a script code. Example: `zh-Hans` in the UAE is `zh-Hans-AE` at `/zh-hans-ae/`.

### Market prices

A market has a **Sale Price List** and an optional **Compare-at Price List**. Both must be selling price lists in one currency. The market currency is the currency of the sale price list. The primary market uses the two price lists of **Commera Settings** and the store currency.

On a secondary market page, or an API request with that market's `_country`, products, product cards, variants and `catalog.get_items` show the prices and the currency of the market. Every market, the primary market too, uses one price rule:

- `price` is the rate in the sale price list. When the item has no sale rate, `price` is the rate in the compare-at price list, and the item shows no compare-at price. Commera does not convert currency.
- `compare_at_price` is the rate in the compare-at price list, only when the item has a sale rate and the compare-at rate is higher. `catalog.get_items` gives it as `list_price`, which is `null` otherwise.
- A product card shows its lowest size price. The card `compare_at_price` is the compare-at rate of that size, only when that size has a sale rate and the compare-at rate is higher. Example: size M at 300 (sale) from 400, and size L at 250 (compare-at rate only). The card price is 250, with no crossed-out price.
- The grid price filters, the price sort, the "On sale" filter, the discount sort and the price facet use the card price, calculated over all sizes of the product (`commera/card_prices.py`). A size filter does not change the card price.
- The card price query calculates only the candidate products: a pinned product list, the page of a grid without a price sort or price filter, or the products that the other grid filters keep. It reads each size once.
- In a secondary market, an item with a rate in neither list has `price: null` and `available: false`. `cart.add_lines` and `cart.set_lines` refuse it. `cart.update_lines` and `cart.set_lines` refuse a higher quantity of it, but a lower quantity or a removal is always allowed.
- A product card is available only when one size has both a market price and stock.
- The price facet (`facets.price`) has the `min`, `max` and `currency` of the market.
- The primary market keeps its prices and currency. An item with a rate in neither list has a price of 0 there, as before.
- A market with no sale price list keeps the store prices. This occurs before the schema sync, or when the backfill patch could not fill the market.

Only base Item Price rows set a public price: a row with a customer or a batch is not shown, not used in a filter or a facet, and does not make an item available (`commera/base_prices.py`). Item Price validity dates do not apply.

The product OG card (`/og-image/<handle>.jpg`) shows the store price. A secondary market page links the card without a price: `/og-image/<handle>.jpg?price=none`, which has its own cache file.

The patch `set_market_price_lists` gives each market without a sale price list the Commera Settings lists: the sale price list (or the default price list when there is no sale list) as the sale price list, the default price list as the compare-at list, and their currency. The market then prices every item like the primary market. It logs a market it cannot fill.

### Market cart

The cart uses the price rule above, in every market (`commera/cart_prices.py`):

- The cart quotation uses the sale price list and the currency of the current market, and keeps the market handle in the field **Market** (`commera_market`). The Sales Order gets the field from the quotation. Two markets can share a sale price list and a currency, so Commera reads the market from this field, not from the price list. An empty field (a document that staff made) means the store prices. ERPNext prices each line from the sale price list. A line that only the compare-at price list prices gets the compare-at rate. Commera does not convert currency.
- A line with a rate in neither list has `available: false` and a price of 0, in the primary market too. It is not in the subtotal or in the discounts. `cart.add_lines` refuses such an item, and checkout refuses a cart that has one. The message gives the product title and size.
- The server cart keeps the handle of its market (`market`). A request in another market prices the same cart in the new market and currency. A read does not save the change; the next change to the cart saves it.
- After a switch, each discount code that takes nothing off in the new market is removed. The priced cart lists the code one more time with `removed: true` and the reason.
- A checkout quotation priced in another market (another handle, or a changed sale price list or currency) is rebuilt (`cart_needs_refresh`). Payment refuses it until it is rebuilt. A cash on delivery confirmation does the same check, also when it is sent without checkout.
- A paid gateway order is placed at the rates of the quotation that the shopper paid, also when the catalog of its market changed after the payment started. If the market no longer prices a line, or the market is deleted, Commera adds a comment to the Sales Order for staff. The check that the charged amount equals the cart total does not change: a different amount is refused.
- A discount that excludes sale items reads the lists of the market in the **Market** field. A document with no market reads the store lists. An item is on sale when its sale rate is below its compare-at rate.
- With the Stock Settings option "Auto insert Item Price if missing", ERPNext adds a price from the rate of a line that has none. Commera skips this insert for the lines of cart quotations and orders, of invoices made from cart orders, and for all pricing that Commera does for the cart and for order placement (`commera/item_price_guard.py`). Commera does not change the rate of the line. Commera installs this guard at the start of each web request and background job (`before_request`, `before_job`).

### Market address countries

An address is in the countries of the current market (`commera/localization/address_countries.py`). A secondary market has its own countries. The primary market has every country that no enabled market claims, so the countries of a disabled market belong to the primary market.

- `shop.list_countries` gives the countries of the current market.
- `shop.get_address_format` gives the `states` of one country, with its `state_label` and `postcode_label`. An empty `states` means the state is free text. `checkout.set_addresses` saves a typed state in its listed spelling and refuses a state that is not in the list. It saves a phone sent as "+<dial code> <number>" as the dial code and the digits, without a leading 0.
- `shop.list_other_market_countries` gives the countries of each other enabled market: `market` (the handle), `title` (the group label), `currency` and `countries`. The label of a secondary market is its name. The label of the primary market is "Other countries", because the primary market has the name of the company country. To use a country from this list, switch to its market first: send its `_country`, or open the market URL. The cart then moves to that market and gets the market prices.
- `checkout.set_addresses` refuses a billing or shipping country, typed or from a saved address, that is not in the market of the cart. The error is `AddressCountryError`. Its message names the market of the country, or the current market when the country is in the primary market.
- An account address book can keep addresses in any country.
- The Starter theme lists the other markets in their own groups, below the market countries. If the shopper picks one of these countries, the theme asks: "United Arab Emirates is in the Gulf market. Switch to shop in AED?". For a country of the primary market, it asks: "India is not in the Gulf market. Switch to shop in INR?". **Switch** opens the same page in that market and keeps the form. **Not now** puts the country back.
- In a secondary market, a new address starts in a country of the market: the country of the URL or `_country` when the market has it, else the first country of the market. This applies to the Starter, Summer and default themes. In the primary market, each form keeps its own default.

The cart keeps the store price list and currency. Search sorting and price filters on the search index, and taxes, do not use market prices yet.

**Limitation (v1).** A regional language, such as `pt-BR`, shows in the primary market only, at its own URL (`/pt-br/`). To serve Portuguese in a market, publish the base language `pt` and add it to the market. A market saved before this rule can keep its regional rows. Commera serves no URL for them. You can still remove those rows or disable the market.
