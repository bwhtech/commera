# Events, checkout hooks, and the SDK

Docs: [events](https://docs.bwh.tech/commera/developers/plugin-reference/events.md), [hooks](https://docs.bwh.tech/commera/developers/plugin-reference/hooks.md), [SDK](https://docs.bwh.tech/commera/developers/plugin-reference/sdk.md), [testing](https://docs.bwh.tech/commera/developers/plugin-reference/testing.md). Read the page for exact arguments and event data.

## Event or hook

An event runs after the change is committed, in a background job. It cannot stop anything. Use it for side effects: call an API, make a record, send a message.

A hook runs inside the shopper's request and changes the result. Never call a remote API or save a record in one.

## Events

```python
# hooks.py
commera_events = {"order_paid": ["my_app.orders.on_order_paid"]}
```

```python
# my_app/orders.py
import frappe
from commera.sdk import orders
from commera.sdk.events import CommeraEvent


def on_order_paid(event: CommeraEvent):
	if frappe.db.exists("Print Job", {"event_id": event.id}):
		return
	order = orders.get_order(event.reference_name)
	frappe.get_doc(
		{"doctype": "Print Job", "event_id": event.id, "sales_order": order["name"], "email": order["email"]}
	).insert()
```

Make `event_id` a unique field. `event.id` stays the same on a retry.

| Area | Events |
|---|---|
| Orders | `order_placed`, `order_paid`, `order_fulfilled`, `order_shipment_dispatched`, `order_delivered`, `order_cancelled`, `order_refunded`, `order_returned`, `order_updated`, `discount_used` |
| Products | `product_updated`, `inventory_changed` |
| Store content | `collection_updated`, `page_updated`, `menu_updated` |
| Gift cards | `gift_card_issued`, `gift_card_updated`, `gift_card_redeemed`, `gift_card_credited`, `gift_card_debited`, `gift_card_disabled`, `gift_card_expired` |
| Carts | `cart_created` |

- `order_paid` never fires for an order with a total of 0. To act on every order, handle `order_placed`.
- A cash on delivery order is a draft until staff confirm it, and `order_paid` fires only when the cash is recorded. `orders.record_shipment` refuses a draft.
- `event.data` is a snapshot from when the event fired. Call `orders.get_order` for current values.
- A handler runs as a user with every desk role. There is no request and no shopper session.
- When a handler raises, Commera retries it 5 times over about 9 hours. Let an API failure raise. Do not catch it and carry on.
- Before a call to a partner's API, send a stable ID, such as the order name, so that a retry does not create a second order there.

## Checkout hooks

```python
# hooks.py
commera_hooks = {
	"validate_cart": ["my_app.cart.get_cart_refusal"],
	"cart_fees": ["my_app.cart.get_cart_fees"],
}
```

| Key | Function | Returns |
|---|---|---|
| `validate_cart` | `(quotation)` | A message that refuses checkout, or `None` |
| `validate_discount_code` | `(quotation, code)` | A message that refuses the code, or `None` |
| `cart_fees` | `(quotation)` | A list of `{"description", "amount"}`. An amount is above 0 |
| `delivery_options` | `(quotation, options)` | The options to keep. Match them by `title`. You can change `amount`, `label`, and `description`, but not add one |
| `payment_methods` | `(quotation, methods)` | The method names to keep. Cash on delivery is `COD` |

- To refuse a cart, return the message. Do not call `frappe.throw`: the shopper would see "Something went wrong" instead of your message.
- Wrap each message and fee description in `frappe._()`.
- Commera asks for fees again on each cart change and replaces the old ones, so return the full list every time.

Three more keys hold lists, not functions: `shipping_providers` and `payment_connectors` (start with `bench commera shipping-provider new` and `bench commera payment-gateway new`), and `translatable_resources` (see the plugin kit README).

No Commera hook refuses a cancellation. Use a Sales Order `before_cancel` doc event, and return early unless `doc.order_type == commera.sdk.STORE_ORDER_TYPE`.

## SDK

Import a module, then call it: `from commera.sdk import orders`. Each read checks the user's permissions.

| Call | Use |
|---|---|
| `orders.get_order(sales_order, extra_fields)` | One order. `extra_fields` reads your own Sales Order fields into `plugin_fields` |
| `orders.get_orders(sales_orders, extra_fields)` | Many orders, in a dict by name. Use it instead of a loop over `get_order` |
| `orders.record_shipment(sales_order, awb, carrier, status, tracking_url)` | Adds a shipment, or updates the one with the same `awb`. All but the first argument are by keyword |
| `catalog.get_items(item_codes)` | Price and stock, in a dict by item code |
| `cart.get_cart()` | The shopper's cart, only after checkout has started. See [storefront.md](storefront.md) for the cart page |
| `cart.set_cart_fields(values)` | Saves your own Quotation fields on the cart and prices your fees again |

To carry a value from the cart to the order, add a Custom Field with the same name to Quotation and Sales Order. ERPNext copies it across.

The other SDK modules, such as `discounts`, `shop`, and `gift_cards`, are in `apps/commera/commera/sdk/`.

A webhook from a partner arrives as Guest. Check its signature first, then use `as_plugin_user`:

```python
import frappe
from commera.sdk import as_plugin_user, orders


@frappe.whitelist(allow_guest=True, methods=["POST"])
def shipment_webhook():
	payload = frappe.parse_json(frappe.request.get_data(as_text=True))
	validate_signature(frappe.request)  # your own check, which throws
	with as_plugin_user("my_app"):
		orders.record_shipment(payload["order"], awb=payload["awb"], tracking_url=payload.get("tracking_url"))
```

## Install and permissions

Point `after_install` and `after_migrate` at one function that creates Custom Fields and roles. It runs on every migrate, so it must be safe to repeat.

```python
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def after_install():
	field = {"fieldname": "my_app_gift_wrap", "label": "Gift Wrap", "fieldtype": "Check", "module": "My App"}
	create_custom_fields({"Quotation": [field], "Sales Order": [field]}, update=True)
```

- Give your DocTypes permissions for the dashboard's roles. `Commera Admin` runs the store. `Commera User` opens only plugin pages and cannot read orders, products, or customers, so it never sees your cards and actions. On a page for that role, return only what the page needs, after your own check.
- In a method that takes a record name, load the record and call `doc.check_permission("write")` before you change it.
- Use `ignore_permissions=True` only after your own check.
- Name a settings DocType after the plugin. ERPNext already has many general names, such as `POS Settings`.

## Tests

Use `frappe.tests.IntegrationTestCase` on a test site, never on a live store. The class rolls back once, at its end, so use a new value in each test for a unique field.

```python
from commera.sdk.events import CommeraEvent
from frappe.utils import now_datetime

event = CommeraEvent(
	id=f"{sales_order}-order_paid",
	name="order_paid",
	reference_doctype="Sales Order",
	reference_name=sales_order,
	data={},
	created_at=now_datetime(),
)
```

- Run a handler as `commera-plugins@commera.local`, as Commera does.
- Use a real order, not a made-up name or `ignore_links`: a Link field to a missing order fails on the next save. Commera has no helper for this, so add one:

```python
import frappe
from commera.sdk import STORE_ORDER_TYPE
from frappe.utils import nowdate


def make_store_order(**fields):
	suffix = frappe.generate_hash(length=8)
	item = frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": f"TEST-{suffix}",
			"item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
			"stock_uom": "Nos",
			"is_stock_item": 0,
		}
	).insert()
	customer = frappe.get_doc({"doctype": "Customer", "customer_name": f"Test {suffix}"}).insert()
	order = frappe.get_doc(
		{
			"doctype": "Sales Order",
			"customer": customer.name,
			"order_type": STORE_ORDER_TYPE,
			"company": frappe.db.get_value("Company", {}),
			"delivery_date": nowdate(),
			"items": [{"item_code": item.name, "qty": 1, "rate": 100}],
			**fields,
		}
	).insert()
	return order.submit()
```

- For a hook that reads `quotation.items`, build the fake cart with `types.SimpleNamespace`. On a `frappe._dict`, `.items` is the dict method.
- The [testing page](https://docs.bwh.tech/commera/developers/plugin-reference/testing.md) shows how to run the real delivery queue in a test.
