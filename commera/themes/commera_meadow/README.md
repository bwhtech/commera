# Commera Meadow

A child of Commera Standard for bags, watches, shoes, and accessories. Soft sage pages, white rounded surfaces, moss-green text, and a butter accent.
It ships its own home, product list, and product pages. Cart, checkout, account, search, header, and footer come from Commera Standard, in the Meadow colours and font.

## Sections

| Section | What it shows |
| --- | --- |
| `split_hero` | A text panel beside one or two photos of different height |
| `collection_carousel` | A row of rounded collection cards that scrolls sideways |
| `feature_grid` | One large photo tile beside four products |
| `large_text` | A large statement |
| `shop_the_look` | A photo beside three products of one collection |
| `photo_steps` | Numbered steps that open, beside a photo |

A card without a chosen collection uses the collections of the main menu, in their order. Shop the look uses the first one.

`main_product.html`, `main_collection.html`, `product_card.html`, and `product_listing.html` are copies of the Standard files with a new layout. Changes to those files must be carried over.

Build the CSS with `npm run build:commera_meadow` in `commera/themes`.

## Credits

The photos are CC0, from Wikimedia Commons:
[backpack](https://commons.wikimedia.org/wiki/File:Weston-super-Mare_backpack_(Unsplash).jpg),
[wrist](https://commons.wikimedia.org/wiki/File:Watch_on_a_wrist_(Unsplash).jpg),
[handbag](https://commons.wikimedia.org/wiki/File:Fashionable_woman_in_a_skirt_(Unsplash).jpg),
[field](https://commons.wikimedia.org/wiki/File:Countryside_Contemplation_(Unsplash).jpg), and
[workbench](https://commons.wikimedia.org/wiki/File:La_Compagnie_Robinson_2017_(Unsplash).jpg).
Instrument Sans uses the SIL Open Font License. The licence file is beside the fonts.
