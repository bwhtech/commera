# Import products from a file

The file is an .xlsx or .csv with a header row and one row per color and size. Rows with the same title become one product. APIs are `commera.api.admin.` + the name.

1. Get the file URL with `read_attachment` (no `file` argument lists the files of this chat).
2. `imports.validate_import(file_url, column_mapping, default_collection)` checks it and writes nothing.
   - `mapping` in the answer shows which column fills which field: title, collection, color, size, sale_price, compare_at_price, stock. Here `collection` means the product's category.
   - `sale_price` is what the shopper pays. `compare_at_price` is the higher, struck-through price.
   - When `missing` is not empty or a column is matched wrongly, call it again with `column_mapping` = `{"<header>": "<field>"}` for every header, `""` for one to skip.
   - "Collection does not exist" means the **category** is missing. Do not make a collection. Ask, call `catalog.create_category(title, top_level)` with the name in the file and `top_level` 1, then validate again.
   - When the file has no category, pass one category name as `default_collection`.
3. Tell the user how many products are ready, and list the rows with an error and their reason. A product with one bad row is not imported at all.
   - To fix a price or category without a new file, pass `repairs={"cells": {"<row number>": {"sale_price": "499"}}}` to both calls.
4. When the user also attached photos named like `cotton-tee-black-1.jpg`, `imports.match_import_images(file_url, column_mapping, image_files, default_collection, repairs)` pairs them with products and writes nothing. `image_files` is `[{"file_name": "", "file_url": ""}]`. Turn `matched` into `image_assignments` = `{"<key>": ["<file_url>"]}`.
5. `imports.run_import(file_url, column_mapping, image_assignments, default_collection, repairs)` with the same arguments. Products are made as drafts, with stock.
6. Ask, then publish with `imports.publish_imported_products(item_templates)`.

Never run the same file twice: titles that exist are refused.
