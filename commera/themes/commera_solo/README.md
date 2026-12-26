# Commera Solo

A child of Commera Standard for brands with one or a few products. It has a cream page, plum text, a berry accent, soft
Fraunces headings, and colour blocks with wavy edges. It ships its own home, product list, and product pages.
Cart, checkout, account, search, header, and footer come from Commera Standard, in the Solo colours and fonts.

Product tiles stay light in dark mode, so transparent cut-outs of dark products stay visible.

## Sections

| Section | What it shows |
| --- | --- |
| `shape_hero` | A heading, a button, and one product cut-out on a coloured shape |
| `benefits` | Up to four icons with a title and a text |
| `product_spotlight` | One product with its photo, price, and a link. The newest product by default |
| `steps` | Up to three numbered steps on a plum block |
| `comparison` | A table that compares your shop with another way to buy |
| `faq` | Questions that open and close |

The product page has three optional benefit lines. They are empty by default.

`main_product.html`, `main_collection.html`, `product_listing.html`, `product_grid.html`, and `product_card.html` are copies of the
Standard files with a new look. Copy new behaviour here when the Standard files gain it.

Build the CSS with `npm run build:commera_solo` in `commera/themes`.

## Credits

`hero-camera.webp` is cut out of [Vintage camera](https://commons.wikimedia.org/wiki/File:Vintage_Camera_(Unsplash).jpg), CC0, from Wikimedia Commons.

Fraunces and Figtree use the SIL Open Font License. The licence files are beside the fonts.
