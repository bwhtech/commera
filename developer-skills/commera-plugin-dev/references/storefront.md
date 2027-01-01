# Storefront blocks, scripts, and styles

A plugin can add HTML, JavaScript, and CSS to the store without a change to its theme.

```python
# hooks.py
commera_storefront_blocks = {"cart_banner": ["my_app/templates/storefront/gift_wrap.html"]}
commera_storefront_include_js = ["/assets/my_app/js/gift_wrap.js"]
commera_storefront_include_css = ["/assets/my_app/css/gift_wrap.css"]
```

| Slot | Where it shows |
|---|---|
| `cart_banner` | On the cart page and in the cart drawer |
| `checkout_banner` | On the checkout page |
| `page_overlay` | On every page except checkout. Use it for a popup |

- **It is off until staff turn it on**, in Settings > Plugins, with Run on the storefront. Run `bench --site <site> migrate` after you add the first of these hooks, or the switch does not show. Tell the user to turn it on.
- **Scripts and styles do not load on the checkout page.** A `checkout_banner` must work as plain HTML.
- A block path starts with the app's name and must be a file inside the app. An asset path starts with `/assets/<app>/`. Commera skips any other path, or a block that raises, and writes an Error Log.

## Blocks

A block is a Jinja template. It gets `store_name`, `currency`, `language`, `is_guest`, and `localization`:

```html
<div class="my-app-gift-wrap" data-gift-wrap>
	<p>{{ _("Add gift wrap to this order") }}</p>
	<button type="button" data-gift-wrap-add>{{ _("Add gift wrap") }}</button>
</div>
```

- Every page shows the block to every shopper. Keep slow work and shopper data out of it, and load those with a script.
- Wrap text in `_()`, and pass each link through `url()`, so that both follow the shopper's language.
- Start each CSS class with the app's name. The theme's CSS is on the same page, and its Tailwind build does not include your classes.

## Save a shopper's choice

Add a Custom Field to Quotation and Sales Order, and save it with the SDK. A guest has a cart too, so the method allows guests and limits calls:

```python
import frappe
from commera.sdk import cart
from frappe.rate_limiter import rate_limit


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=30, seconds=60)
def set_gift_wrap(enabled: bool):
	return cart.set_cart_fields({"my_app_gift_wrap": int(enabled)})
```

Call it from the script with the page's CSRF token. Some Frappe versions refuse a signed-in shopper's request without it:

```js
const response = await fetch('/api/v2/method/my_app.api.set_gift_wrap', {
	method: 'POST',
	headers: {
		'Content-Type': 'application/json',
		'X-Frappe-CSRF-Token': window.commera_storefront_config?.csrf_token ?? '',
	},
	body: JSON.stringify({ enabled }),
})
const { data } = await response.json()
```

It works from the cart page on, and only on the shopper's own cart. A `cart_fees` hook can then read the field and add the fee. The result has the new `total` and `plugin_fees`, to show on the page.

**The cart page cannot read the field back.** Before checkout starts, `cart.get_cart()` raises `frappe.PermissionError` for a guest and returns `None` for a signed-in shopper. Never call it to fill in a control on the cart page. Keep the shopper's choice in `localStorage` as well, set the control from there, and save it again when the page loads.
