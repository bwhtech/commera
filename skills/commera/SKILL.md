---
name: commera
description: Overview of a Commera online store - how it is doing, sales and stock reports, finding customers and customer notes, plus the data model and the rules for changing store records. Use for store performance, reports or customers, and for any Commera request no other Commera skill covers.
---

# Commera

Commera is an online store built on ERPNext. The dashboard is at `/commera`.

## Load the skill for the job

Call `load_skill` with the name:

| The user wants to | Skill |
|---|---|
| Add, change, price, publish, stock, import or group products | `commera/products` |
| Ship, track, take payment for, return, refund, or cancel an order | `commera/orders` |
| Make or change a discount, code or free shipping offer | `commera/discounts` |
| Issue, freeze, or check gift cards | `commera/gift-cards` |
| Set up delivery, taxes, payments, pickup, logo, contact details, or go live | `commera/store-setup` |
| Change info pages or the header and footer menus | `commera/storefront-content` |
| Win back carts, send automatic emails, handle reviews | `commera/marketing` |
| Approve wholesale buyers or price quotes | `commera/wholesale` |
| Sell in another country, currency, or language | `commera/markets-languages` |
| Change how the store looks | `commera/commera-themes` |
| Add a tool or page to the dashboard | `commera/custom-plugins` |

## Data model

```
Item (product template, has_variants=1)       name = item_template
 ├─ Style Attribute Configurator              the option axis, e.g. Color
 └─ Style Attribute Variant                   one option, e.g. "Tee - Red": what is published and priced
     └─ sizes (Color Size Item)               size + item_code → a real size Item that is sold
```

- **Price**: an `Item Price` on each size Item. `Commera Settings.default_price_list` is the regular (compare-at) price, `sale_price_list` the sale price. The shopper pays the sale price when it is set.
- **Stock**: the `Bin` of each size Item in `Commera Settings.ecommerce_warehouse`.
- **Collection**: a `Commera Collection`. Its products are its `Collection Product` rows.
- **Category**: the product's `Item.item_group`. It drives tax and accounting, not the collections.
- **Order**: a `Sales Order`. A package is a `Delivery Note`.
- **Discount**: a `Commera Discount`, never a Pricing Rule or Coupon Code.
- **Gift card**: a `Commera Gift Card`. It is money the store owes, not a discount.
- **Review**: a `Product Review` on an option.

## Rules

- **Never `create`, `update`, or `delete` an Item, Item Price, Bin, Style Attribute Variant, Style Attribute Configurator, Commera Collection, Stock Entry, Sales Order, Delivery Note, Sales Invoice, Payment Entry, Quotation, Commera Discount, Commera Gift Card, or Automation Flow with the generic record tools.** Each is one of several linked records. A direct write breaks the product or order. Use the Commera APIs.
- An API below or in another Commera skill is `commera.api.admin.` + its name, unless it is written in full. Call it with `call_api`.
- Reads run at once. Each write asks the user to approve it. Say what will change, with names, prices, and quantities, before you call it.
- Never guess a price, quantity, address, or tax rate. Ask.
- Read at most 50 rows in one call. Page with `start` and `page_length`.

## Read

| Task | API |
|---|---|
| Revenue and order stats, recent orders, low stock, options that need attention | `orders.get_overview()` |
| Sales by month | `analytics.get_revenue_report(months)` |
| Inventory value | `analytics.get_inventory_report(months)` |
| Storefront traffic | `analytics.get_storefront_report(months)` |
| Best sellers | `catalog.get_top_products(limit)` |
| Customers | `customers.get_customers(search, tab, sort_by, sort_order, start, page_length)`. `tab` is all, repeat, or no_orders. `sort_by` is name, orders, spent, since, or last_order. |
| One customer with orders and spending | `customers.get_customer(customer)` |

`get_overview` lists only the newest few orders, and its orders to ship include unconfirmed ones. For a count, read `total` from `orders.get_orders(status="to_ship", stage="confirm", page_length=1)`.

The three reports need the System Manager role. Without it, answer from `get_overview`.

## Write

| Task | API |
|---|---|
| Customer note, seen only by staff | `customers.save_customer_note(customer, note)` replaces the note, so keep the text that is there |

## Links

Link each record you mention: `/commera/customers/<id>`, `/commera/orders/<name>`, `/commera/products/<name>`, `/commera/analytics`.
