# Commera Atelier

A child of Commera Standard for bags, watches, leather, and jewellery. It ships its own home, product list, and product pages.
Cart, checkout, account, search, header, and footer come from Commera Standard, in the Atelier colours and fonts.

It has no settings of its own, so it uses the logo, social links, and card shape set on Commera Standard. Corners are square unless the merchant picks another corner style.

## Sections

| Section | What it shows |
| --- | --- |
| `photo_hero` | A full-screen photo under a transparent header, with text low on the image |
| `brand_statement` | A short centred statement |
| `product_tabs` | Products of up to five collections, one tab each |
| `collection_mosaic` | One large collection tile and two stacked ones |
| `marquee` | A slow line of text and small photos. It stops on hover and with reduced motion |
| `overlapping_images` | Two overlapping photos beside a text |
| `photo_banner` | A full-width photo with text |
| `service_columns` | Up to four short notes with icons |
| `product_recommendations` | The Standard section, centred |

A tab or a tile without a chosen collection uses the collections of the main menu, in their order.

`main_product.html`, `main_collection.html`, `product_card.html`, and `product_listing.html` are copies of the Standard files with a new layout. Changes to those files must be carried over.

Build the CSS with `npm run build:commera_atelier` in `commera/themes`.

## Credits

The photos are CC0, from Wikimedia Commons:
[duffel bag](https://commons.wikimedia.org/wiki/File:Leather_duffel_bag_on_the_ground.jpg),
[glove](https://commons.wikimedia.org/wiki/File:Businessman's_leather_glove_(Unsplash).jpg),
[necklace](https://commons.wikimedia.org/wiki/File:Painting_1_(Unsplash).jpg),
[leather](https://commons.wikimedia.org/wiki/File:A_bunch_of_magenta_leather.jpg), and
[watch](https://commons.wikimedia.org/wiki/File:Adjusting_the_tie_(Unsplash).jpg).
Cormorant and Hanken Grotesk use the SIL Open Font License. The licence files are beside the fonts.
