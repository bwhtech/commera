---
name: discounts
description: Creates, tests, changes, and stops discounts in a Commera store - percentage and fixed amount codes, automatic sales, spend more save more, buy X get Y, free shipping, first order offers, limits, end dates, and bulk unique codes. Use when the user asks for a coupon, promo code, offer, sale, free shipping a sale that ends on a date, or how a discount is performing.
---

# Discounts

A discount is a `Commera Discount`. Never use an ERPNext Pricing Rule or Coupon Code: they clash with these. Never write the record with the generic tools.

APIs are `commera.api.admin.` + the name, called with `call_api`. Reads run at once. Each write asks the user to approve it.

| Task | API |
|---|---|
| List | `discounts.get_discounts(tab, search, start, page_length)` |
| One, with orders, sales, and amount given | `discounts.get_discount(name)` |
| Find products, categories, brands, or customers | `discounts.search_targets(target_type, search)`. `target_type` is Item, Item Group, Brand, or Customer. Use `value`. Add `sellable=1` with Item to get sizes for a test. |
| Customer groups, delivery options, currency | `discounts.get_editor_options()` |
| Try it on a cart, nothing is saved | `discounts.test_discount(discount, lines, payment_kind, first_order, codes)` |
| Create, or change when `name` is set | `discounts.save_discount(discount)` |
| Unique codes | `discounts.create_codes(name, count, prefix)` |
| Delete one that no order used | `discounts.delete_discount(name)` |

## Make one

1. Settle the offer: how much, on what, code or automatic, when it ends. Ask only for what you cannot tell. Without an end date or a limit it runs until someone stops it, so say that.
2. Look for a live discount that already does this, or one it will stack with.
3. Build the `discount` from the fields below. Set every field you rely on. A test does not fill in defaults, so without `applies_to` it shows no discount.
4. Run `test_discount` with 1 or 2 real sizes: `lines=[{"item_code": "", "qty": 2}]`, and `codes=["SAVE10"]` for a code. Check `discount` is what the user expects. `reasons` says why it did not apply. Test just below a minimum too.
5. Show the offer in one line with an example ("a ₹2,000 cart pays ₹1,800"), then `save_discount`.

## Fields

- Always: `title`, `method` (Code or Automatic), `discount_type`, `enabled` 1, and `code` when the method is Code.
- Dates: `starts_on`, `ends_on`, as YYYY-MM-DD. Both days are included.
- Who: `eligibility` is Everyone, First Order, Customer Groups (with `customer_groups` = `[{"customer_group": ""}]`) or Specific Customers (with `customers` = `[{"customer": ""}]`).
- Minimum: `minimum_requirement` is None, Subtotal (with `minimum_subtotal`) or Quantity (with `minimum_quantity`).
- Payment: `payment_condition` is Any, Prepaid, or Cash On Delivery.
- Limits: `usage_limit` (all orders), `once_per_customer` 1, `budget` (total money given away).
- Stacking: `combines_with_product`, `combines_with_order`, `combines_with_shipping`, 0 or 1. Two discounts stack only when both allow it.

| Offer | Fields |
|---|---|
| 10% off products | `discount_type` Amount Off Products, `value_type` Percentage, `value` 10, `applies_to` All Products |
| ₹100 off each item | the same with `value_type` Fixed Amount, `fixed_applies_to` Each Item. For ₹100 off once, Once Per Order. |
| Only some products | `applies_to` Specific Products, Specific Collections, or Specific Brands, and `targets` = `[{"role": "Applies To", "target_type": "Item", "target": ""}]`. Specific Collections means product **categories**: `target_type` is Item Group. For a collection made in the dashboard, use Specific Products with its products. Use role Excluded to leave some out. |
| Not on sale items | `exclude_sale_items` 1 |
| ₹200 off the order | `discount_type` Amount Off Order, `value_type` Fixed Amount, `value` 200 |
| Spend more, save more | Amount Off Order, `tiered` 1, `tiers` = `[{"minimum_subtotal": 1000, "value": 5}, {"minimum_subtotal": 2000, "value": 10}]` |
| Buy 2 get 1 free | `discount_type` Buy X Get Y, `buy_requirement` Quantity, `buy_value` 2, `get_quantity` 1, `get_value_type` Free, and `targets` with one row of role Buys and one of role Gets. `uses_per_order` limits repeats. |
| Free shipping | `discount_type` Free Shipping, `shipping_percentage` 100 |

## Change or stop

Read it with `get_discount`, then send `name` and only the fields that change. To stop it, `save_discount` with `enabled` 0. A discount an order used cannot be deleted. A child table (`targets`, `tiers`, `customers`) is replaced as a whole.

For unique codes, make the discount first, then `create_codes`. The user downloads the list from the discount's page.

Link each one: `/commera/discounts/<name>`.
