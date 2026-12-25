# Commera Avenue

A child of Commera Standard for fashion stores with a large, fast-changing catalogue: white pages, aubergine ink, and a persimmon accent for sales.
It ships its own home, product list, and product pages. Cart, checkout, account, header, and footer come from Commera Standard, in the Avenue colours and fonts.

It has no Settings doctype, so the logo, social links, corners, and card shape set on Commera Standard carry over.
The brand colour and fonts do not: they belong to this theme.

## Sections

| Section | What it shows |
| --- | --- |
| `campaign_hero` | A wide photo with a large headline and up to two buttons |
| `collection_row` | Up to five tall collection tiles. A tile with no collection shows the next one in the store menu |
| `featured_products` | Newest, on-sale, collection, or hand-picked products, five in a row (replaces the Standard section) |
| `collection_products` | Products from one collection. With none chosen, the first in the store menu |
| `split_banner` | One or two photos side by side, each with text and a button |
| `arch_story` | Text beside an arch-shaped photo with a smaller photo over its corner |
| `promo_band` | A large message on the accent or ink colour |
| `product_recommendations` | Five related products (replaces the Standard section) |

`main_product.html`, `main_collection.html`, `product_card.html`, `product_grid.html`, and `product_listing.html` are copies of the Standard files with a new layout.
Keep their behaviour in step with Standard.

Build the CSS with `npm run build:commera_avenue` in `commera/themes`.

## Credits

The photos are CC0, from Wikimedia Commons:
[Winter Fashion](https://commons.wikimedia.org/wiki/File:Winter_Fashion_(Unsplash).jpg) (`campaign-scarf`),
[Flawless Hairflip](https://commons.wikimedia.org/wiki/File:Flawless_Hairflip_(Unsplash).jpg) (`floral-blouse`),
[Woman in a dress](https://commons.wikimedia.org/wiki/File:Woman_in_a_dress_(Unsplash_m1WzQ4jkWF8).jpg) (`seaside-skirt`),
[French Braid](https://commons.wikimedia.org/wiki/File:French_Braid_(Unsplash).jpg) (`braid-steps`), and
[Fashionable Faux Fur](https://commons.wikimedia.org/wiki/File:Fashionable_Faux_Fur_(Unsplash).jpg) (`striped-tee`).

Bricolage Grotesque and Host Grotesk use the SIL Open Font License. The licence files are beside the fonts.
