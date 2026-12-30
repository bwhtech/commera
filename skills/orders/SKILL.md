---
name: orders
description: Handles orders in a Commera store - finding orders, confirming, packing, shipping, splitting, and holding packages, tracking numbers, delivery, recording cash or bank payments, returns, and refunds. Use when the user asks about an order or what needs shipping, or wants to ship, track, deliver, collect payment for, return, refund, or cancel one.
---

# Orders

An order is a `Sales Order`. A package is a `Delivery Note`: a draft one is packing, a submitted one is shipped.

APIs are `commera.api.admin.` + the name unless written in full, called with `call_api`. Reads run at once. Each write asks the user to approve it. Never submit, cancel, or edit a Sales Order, Delivery Note, Sales Invoice, or Payment Entry with the generic record tools: payment, stock, and emails would go out of step.

## Read

| Task | API |
|---|---|
| Orders | `orders.get_orders(status, search, stage, start, page_length)`. `status` is to_ship, unpaid, shipped, or closed, or empty for all. With to_ship, `stage` confirm or pack narrows it. `search` matches the order number or customer name. |
| One order | `orders.get_order(sales_order)` |
| What can be refunded | `commera.api.admin.refunds.get_sales_order_refund_status(order_id)` |

In `get_order`:

- `state.key` is where the order is. `confirmation_pending` must be confirmed before anything ships.
- `items` are the ordered lines, each with a `so_detail`.
- `packages` have an `id` (the `delivery_note` below), a `status` and `lines`, each with a `dn_detail`.
- `amount_due` is what the customer still owes.
- `returns.eligible` maps each item code to the quantity that can come back.

Read the order again before each change. A teammate may have shipped it.

## Ship

| Task | API |
|---|---|
| Confirm a cash on delivery order | `orders.confirm_order(sales_order)` |
| Ship now, all of it or some lines | `fulfilment.fulfil_items(sales_order, items)` |
| Pack now, ship later | `fulfilment.mark_processing(sales_order, items)`, then `fulfilment.mark_package_fulfilled(sales_order, delivery_note)` |
| Change a package that is packing | `fulfilment.add_to_package(sales_order, delivery_note, items)`, `fulfilment.split_package(sales_order, delivery_note, items)`, `fulfilment.remove_from_package(sales_order, delivery_note, items)`, `fulfilment.unpack_package(sales_order, delivery_note)` |
| Hold and release | `fulfilment.hold_package(sales_order, delivery_note, reason, note)`, `fulfilment.release_package_hold(sales_order, delivery_note)` |
| Tracking | `fulfilment.set_package_tracking(sales_order, delivery_note, courier, number, url, notify)`. `notify=1` emails the customer. Ask first. |
| Delivered | `fulfilment.mark_package_delivered(sales_order, delivery_note, collected, amount)` |
| Marked delivered by mistake | `fulfilment.mark_package_not_delivered(sales_order, delivery_note)`. The package is shipped again. |
| Undo a shipment | `fulfilment.cancel_package_fulfilment(sales_order, delivery_note)` |

- `items` is `[{"so_detail": "", "qty": 1}]` for lines not packed yet, and `[{"dn_detail": "", "qty": 1}]` to split or remove from a package. `fulfil_items`, `mark_processing` and `add_to_package` take every unshipped line when you leave it out.
- Do not use `orders.fulfil_order`. It records the cash of a cash on delivery order as already collected.
- `reason` is Waiting for stock, Address needs checking, Customer asked to wait, Courier pickup delayed, or Other.
- `collected` is cash or upi when the courier or shop took the money for a cash on delivery order. Leave it out otherwise.
- `mark_package_not_delivered` does not take back a payment. When cash was recorded with the delivery, say that it is still on the order and that a person must cancel that Payment Entry in ERPNext.
- **"Ship A, hold the rest"**: `fulfil_items` with A, then `mark_processing` for the rest, then `hold_package` on the new package.
- **Many orders**: list them with the customer and total, get one yes for the list, then ship one by one. Report the ones that failed and why.

## Payments, returns, and refunds

- **Money received outside checkout**: `fulfilment.record_payment(sales_order, amount, method, expected_due)`. `method` is Cash, UPI, Bank Transfer, and so on. `expected_due` is the `amount_due` you just read. Never record a payment the user has not confirmed.
- **Return**: `commera.api.admin.refunds.return_items(sales_order_id, items)`, `items` = `[{"item_code": "", "qty": 1, "reason": ""}]`. It makes a draft return. Stock comes back only when a person reviews and submits it in ERPNext. It does not refund.
- **Refund**: read `get_sales_order_refund_status` first. When `can_refund` is false, give the `reason`. When it is true:
  1. State the customer, order, and amount, up to `total_refundable`, and wait for a clear yes to that amount. A refund cannot be undone.
  2. When `manual` is true, nothing is sent: the call only records money the user has already given back. Ask first whether they paid it.
  3. Call `commera.api.admin.refunds.create_order_refund(order_id, amount, expected_version)` with its `version`. Leave out `amount` for everything left.
  - To refund as store credit, add `refund_as_gift_card=1`. The customer gets a new gift card instead of money.
  - When the order sold gift cards (`purchased_gift_cards`), a refund can disable them for good. Send the user to the order page to do it.
- **Cancel an order**: there is no safe API for staff yet. Do not cancel the Sales Order yourself. If it was paid, refund it first, because cancelling does not return the money. Then link the order so the user can cancel it in ERPNext.

## Links

Order `/commera/orders/<sales_order>`, all orders `/commera/orders`.
