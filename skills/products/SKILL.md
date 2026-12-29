---
name: products
description: Adds and changes products in a Commera store - titles, options and sizes, photos, prices and sale prices, stock counts, low-stock levels, collections, attributes such as Color and Size with their swatches, tax codes, publishing, and importing products from an Excel or CSV file. Use when the user asks to add, edit, price, set a sale price on, restock, publish, hide, group, import, or delete products, to add, rename, or delete a collection (never delete a Commera Collection record directly), or to add a color or size.
---

# Products

A product has options (what the shopper picks first, e.g. a color) and each option has sizes. Prices, photos, and publishing are per option. Stock is per size. A product with no options has one option with one size.

APIs are `commera.api.admin.` + the name, called with `call_api`. Reads run at once. Each write asks the user to approve it. Never write an Item, Item Price, Bin, Stock Entry, or Commera Collection with the generic record tools: a product is many linked records.

## Read

| Task | API |
|---|---|
| Find products | `catalog.get_products(search, collection, published, start, page_length)`. `name` is the `item_template`. |
| One product | `catalog.get_product(item_template)` |
| Prices of many products | `catalog.get_pricing_rows(search, collection, start, page_length)` |
| Stock | `inventory.get_inventory(availability, search, start, page_length)`. `availability` is low, out, or in_stock. |
| Stock received lately | `inventory.get_stock_movements(start, page_length)` |
| Collections | `catalog.list_collections(search)`, `catalog.get_collection_detail(collection)` |
| Categories | `catalog.search_product_categories(query)`, then use `name` |
| Attributes such as Color and Size, with values, swatches, and how many products use each | `catalog.get_attributes()`, `catalog.get_attribute_values(attribute)` for one |
| Tax rates and tax codes | `taxes.get_product_tax_options()`, `taxes.search_hsn_codes(query)` |
| Photos already uploaded | `files.get_image_files(search)` |
| A background job | `catalog.get_variant_job_status(job_id)` |

In `get_product`, each row of `variants` is an option. Its `name` is the `style_attribute_variant` below, and each of its `sizes` has an `item_code`, prices and stock. Always read the product before you change it.

## Add a product

Ask for whatever is missing in one message: title, price, options and sizes, stock, photos. Do not invent any of them.

1. Find the category with `search_product_categories`. Pick the closest one yourself and name it in your summary.
2. `catalog.create_product(title, category, new_category, options, price, sale_price, collections)`.
   - `options` is up to 3 of `[{"attribute": "Color", "values": ["Red", "Blue"]}, {"attribute": "Size", "values": ["S", "M"]}]`. Reuse the names from `get_attributes`. Leave it out for a product with no choices.
   - `price` is the regular price. Set `sale_price` only when the product is on sale. It must be lower.
   - Pass the category's name as both `category` and `new_category`. It is made when the store does not have it yet.
   - `collections` is a list of collection `name`s, not titles.
   - To make only some combinations, add `combinations=[["Red", "S"], ["Blue", "M"]]`.
   - `queued: true` means more than 50 variants are being made. Check `get_variant_job_status` before you go on.
3. Description: `catalog.update_product(item_template, description)`. HTML is allowed.
4. Photos: `catalog.add_product_images(style_attribute_variant, file_urls)` for each option. Files the user attached to the chat have a URL (`read_attachment` with no `file` lists them). You cannot make or upload a photo.
5. Stock: `inventory.receive_stock(received_quantities={"<item_code>": 10})`.
6. Publish: `catalog.set_product_published(item_template, publish=1)`. Options in `skipped` are not live. Tell the user why.

New products are drafts until step 6. Ask before you publish.

## Change a product

| Task | API |
|---|---|
| Title, category, description, tax | `catalog.update_product(item_template, title, category, description, tax_template, gst_hsn_code)`. Send only what changes. |
| Stop selling it | `catalog.set_product_published(item_template, publish=0)`, or one option with `catalog.set_variant_published(style_attribute_variant, publish=0)` |
| Add or remove options and sizes | `catalog.save_product_options(item_template, add, remove)`, each `[{"option": "Red", "size": "M"}]` |
| Price a whole product | `catalog.save_all_variant_values(item_template, default_rate, sale_rate)` |
| Price one option | `catalog.set_variant_price(style_attribute_variant, default_rate, sale_rate)` |
| Price sizes one by one | `catalog.save_product_prices(style_attribute_variant, size_prices=[{"item_code": "", "default_rate": 0, "sale_rate": 0}])` |
| Weight and package size | `catalog.save_all_variant_values(item_template, weight, length, width, height)` |
| Photo order, or remove one | `catalog.move_product_image(style_attribute_variant, file_url, position)` (0 is the cover), `catalog.remove_product_image(style_attribute_variant, file_url)` |
| Correct a count | `inventory.set_stock(counts=[{"item_code": "", "quantity": 8, "expected_quantity": 10}])`. `expected_quantity` is the count you just read. |
| Low-stock level | `catalog.set_restock_level(item_template, level, item_codes)`. Leave out `item_codes` for every size. |
| Delete | `catalog.delete_product(item_template)`. Works only when it was never sold or stocked. Otherwise unpublish it. |

- **Received or counted?** "10 more came in" is `receive_stock` with 10. "There are 10 on the shelf" is `set_stock` with 10. Ask when it is not clear.
- **Put on sale**: keep `default_rate` and set a lower `sale_rate`. Show the old and new price of each product first. For a sale with an end date, use the `commera/discounts` skill instead.
- **End a sale**: set `sale_rate` equal to `default_rate`. No API removes a sale price.

## Collections

`catalog.create_collection(title)`, `catalog.rename_collection(collection, title)`, `catalog.add_products_to_collection(item_templates, collection)`, `catalog.remove_products_from_collection(item_templates, collection)`, `catalog.delete_collection(collection)`. `collection` is its `name`.

Deleting a collection keeps its products, but its page and any menu link to it stop working. Say how many products are in it, and check the menus with `menus.get_menus()` and `menus.get_editor_data(menu)`.

`update_product` with `collections` replaces every collection of the product. To add one, use `add_products_to_collection`.

A new collection is not in the store's menu. Offer to add it with the `commera/storefront-content` skill.

## Attributes

An attribute is a choice such as Color or Size. Its values are what products pick from.

| Task | API |
|---|---|
| New attribute | `catalog.create_attribute(name, values)`, `values` as one string: `"Cotton, Linen"` |
| Add a value | `catalog.add_attribute_value(attribute, value)` |
| Correct a value | `catalog.rename_attribute_value(attribute, value, new_value)`. Refused once a product uses it. |
| Swatch | `catalog.set_swatch(attribute, value, color, image)`. `color` is hex, `image` is an uploaded file's URL. It replaces both, so send the one you want to keep too. |
| Remove a swatch | `catalog.clear_swatch(attribute, value)` |

- Look in `get_attributes` first. Do not add "Colour" beside "Color", or "Dark Red" when "Maroon" is what the user means.
- No API deletes an attribute or a value. Link `/commera/attributes` and say it cannot be done here.
- A new value is not on any product yet. Add it to one with `save_product_options`.

## Import a file

When the user has a spreadsheet or CSV, call `load_skill` with name `commera/products` and file `import.md` ([import.md](import.md)). For a long list typed in the chat, add the products one by one, or ask for a spreadsheet.

## Links

Product `/commera/products/<item_template>`, collections `/commera/collections`, attributes `/commera/attributes`, inventory `/commera/inventory`, prices `/commera/pricing`.
