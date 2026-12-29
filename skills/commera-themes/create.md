# Create a theme

Every theme inherits `Commera Standard`. You design three pages: home, product list, and product detail. Cart, checkout, account, search, info pages, the header, and the footer come from Commera Standard and take the new colors and fonts on their own. Do not create files for them.

## 1. Agree the look

You need: what the store sells, the mood, and any brand color, logo, or photo. Take what the user already said, and look at an attached picture for its colors. For what the store sells, read a few products with `commera.api.admin.catalog.get_products` and collections with `commera.api.admin.catalog.list_collections`. Ask only for what is still missing, in one message.

Then load `design.md`, `looks.md`, and `sections.md`, and offer two or three directions that are clearly different. For each, give:

- a name and one line on the feel
- page, text, brand, and accent colors, each as a hex code
- heading and text font
- the home page from top to bottom

Say which one you would pick and why. Wait for the choice. When the user says that you decide, or has already described one exact look, take one direction and go on.

## 2. Create the theme

Create the `Shop Theme`: `{"theme_name": "Diwali", "theme_type": "Sections", "parent_theme": "Commera Standard"}`. Use a short name that no theme has. This adds `tailwind.input.css`, `layouts/index.json`, and an example section that you can leave.

## 3. Colors and fonts

Update the `tailwind.input.css` record. Start from the block of the closest look in `looks.md` and change its values. Write the user's brand color exactly as given, for example `--brand: #1f4d3a`. This one file restyles every page, so get it right first.

The theme is finished only when it has `layouts/index.json`, `layouts/products.json`, and `layouts/product.json` of its own.

## 4. Home page

The sections in `sections.md` are tested in dark mode, on phones, and in Arabic, so start each section from its code there and then change its layout to fit the idea. Use four to six sections, at least two of them from `sections.md`. The first is the strongest thing on the page: `statement` for a quiet store, `cover` for a festive or loud one.

Show products in the first or second section, and collections with `mosaic`. A `collection` setting takes the `route_slug` of the collection (`shirts`), not its record name.

The page must look finished today. When you have no text or photo for a section, leave the section out and name it at the end. Never save an instruction such as "Describe your range" as text, and never put an empty color block where a photo would go.

Create the section files, then update `layouts/index.json`, which already exists.

## 5. Product list

Create `layouts/products.json` with `main_collection`. Its settings are `show_filters`, `show_sort`, and `columns` ("3" for large photos, "4" for a big catalog). To change the page heading, copy `sections/main_collection.html` from the parent and change only its layout and classes. A section you replace keeps the parent's `.json`, so do not create one.

The product card has the largest effect on this page and on the home page. Copy `components/macros/product_card.html` from the parent and change only classes. See "Product card" in `sections.md`.

## 6. Product detail

Create `layouts/product.json` with `main_product` first and `product_recommendations` after it. Settings of `main_product`: `thumbnail_position` (side or bottom), `variant_picker` (combined or separate), `show_rating`, `show_quantity`, `show_wishlist`. Keep the parent's "Shipping & returns" block. Then add one section of your own between the two, such as `story` or `notes`.

Do not replace `main_product.html`. It holds the cart, stock, and gift card code. Its buttons, chips, and headings already follow your colors, fonts, and corners.

## 7. Check and hand over

1. Run `check_theme` and correct everything it reports. Confirm that all three layouts exist.
2. Go through "Before you finish" in `design.md`.
3. Give the link `/commera/storefront/theme/<theme name>/editor`. Ask the user to look at all three pages, on desktop and phone, in light and dark mode.
4. Name the photos and texts that are still missing, and where to add them in the editor. You cannot see the pages, so do not say that the design looks right. Ask what to change.

## Seasonal theme

A seasonal theme changes the mood, not the store. Keep the brand's logo and fonts, set the season's `--hue`, `--accent`, and `--plate`, open the home page with `cover`, and leave the list and detail pages calm. Check the live theme first: when it is a theme in Desk, start from its `tailwind.input.css` and sections.
