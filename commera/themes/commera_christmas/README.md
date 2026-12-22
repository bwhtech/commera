# Commera Christmas

A child of Commera Standard for the holiday season. It ships its own home, product list and product pages.
Cart, checkout, account, header and footer come from Commera Standard, in the Christmas colours and fonts.

It has no Settings doctype, so the logo, social links, corners and card shape set on Commera Standard carry over.
The brand colour and fonts do not: they belong to this theme.

## Sections

| Section | What it shows |
| --- | --- |
| `ornament_hero` | Up to five pictures that hang as baubles around the heading, and snow on a shopper's first visit |
| `christmas_countdown` | The days left until Christmas |
| `gift_tags` | Links to collections or filtered lists, drawn as gift tags |
| `greeting_card` | A closing card signed with the store name |

`main_product.html`, `main_collection.html` and `product_card.html` are copies of the Standard files with a new look.
`test_commera_christmas.py` fails when Standard gains behaviour that a copy lacks.

Build the CSS with `npm run build:commera_christmas` in `commera/themes`.

## Credits

The ornaments are cropped from Christmas cards by Jenny Nyström (1854-1946), marked public domain on Wikimedia Commons:
[wrapping presents](https://commons.wikimedia.org/wiki/File:Nystrom_God-Jul_15.jpg), [porridge](https://commons.wikimedia.org/wiki/File:Nystrom_God-Jul_20.jpg),
[car](https://commons.wikimedia.org/wiki/File:Nystrom_God-Jul_09.jpg) and [garland](https://commons.wikimedia.org/wiki/File:Nystrom_God-Jul_14.jpg).
Caprasimo and Nunito use the SIL Open Font License; the licence files are beside the fonts.
