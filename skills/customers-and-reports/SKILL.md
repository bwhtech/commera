---
name: customers-and-reports
description: Answers how a Commera store is doing - revenue, orders, best sellers, low stock, inventory value, and storefront traffic - and finds customers with their orders, spending, and staff notes. Use when the user asks for sales numbers, a report or summary, what needs attention, their best customers, or about one customer.
---

# Customers and reports

APIs are `commera.api.admin.` + the name, called with `call_api`. Reads run at once. Each write asks the user to approve it.

## Reports

| Task | API |
|---|---|
| Revenue and order stats, recent orders, low stock, options that need attention | `orders.get_overview()` |
| Sales by month | `analytics.get_revenue_report(months)` |
| Inventory value | `analytics.get_inventory_report(months)` |
| Storefront traffic | `analytics.get_storefront_report(months)` |
| Best sellers | `catalog.get_top_products(limit)` |

- Start with `get_overview` for "how is my store doing". Give the few numbers that matter and what needs doing, not every field.
- `get_overview` lists only the newest few orders, and its orders to ship include unconfirmed ones. For a count, read `total` from `orders.get_orders(status="to_ship", stage="confirm", page_length=1)`.
- The three `analytics` reports need the System Manager role. Without it, answer from `get_overview`.
- Say which period a number covers. Never estimate a number the API did not give.

## Customers

| Task | API |
|---|---|
| Find or rank customers | `customers.get_customers(search, tab, sort_by, sort_order, start, page_length)`. `tab` is all, repeat, or no_orders. `sort_by` is name, orders, spent, since, or last_order. |
| One customer with orders and spending | `customers.get_customer(customer)` |
| Note seen only by staff | `customers.save_customer_note(customer, note)` replaces the note, so keep the text that is there |

Give a customer's email, phone, or address only when the user asks for it.

## Links

`/commera/customers/<id>`, `/commera/orders/<name>`, `/commera/products/<name>`, `/commera/analytics`.
