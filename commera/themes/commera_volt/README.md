# Commera Volt

A child of Commera Standard for bold product brands, such as audio, cameras, and gear. It has a light grey page, white cards,
heavy wide headings, and one electric orange. It ships its own home, product list, and product pages.
Cart, checkout, account, search, header, and footer come from Commera Standard, in the Volt colours and fonts.

Cards show the whole product on a light tile, also in dark mode, so transparent cut-outs of dark products stay visible.
The second photo of a product fills the card on hover. Set the image fit to "Fit" to show that photo whole.

## Sections

| Section | What it shows |
| --- | --- |
| `inset_hero` | A rounded photo inside the page margins, with a very large heading and two buttons |
| `collection_strip` | A row of small collection tiles. With no tiles, it shows the first six collections of the store |
| `marquee` | Very large text that scrolls across the page. It stops on hover and with reduced motion |
| `mosaic` | Photos, colour tiles, and text in three sizes |
| `feature_band` | One product cut-out on the signature colour, with up to three large figures |
| `photo_tiles` | One to four large photos with a heading and a link |

`main_product.html`, `main_collection.html`, `product_listing.html`, `product_grid.html`, and `product_card.html` are copies of the
Standard files with a new look. Copy new behaviour here when the Standard files gain it.

Build the CSS with `npm run build:commera_volt` in `commera/themes`.

## Credits

All photos are CC0 from Wikimedia Commons. Brand names are retouched out of the photographer and the toy camera.

| Image | Source |
| --- | --- |
| `hero-headphones.webp` | [Headphones on wood](https://commons.wikimedia.org/wiki/File:Headphones_on_wood_in_black_and_white_(Unsplash).jpg) |
| `photographer.webp` | [Boy and camera](https://commons.wikimedia.org/wiki/File:Boy_and_Camera_(Unsplash).jpg) |
| `red-headphones.webp` | [Man with red headphones](https://commons.wikimedia.org/wiki/File:Man_with_red_headphones_(Unsplash).jpg) |
| `film-portrait.webp` | [Girl camera](https://commons.wikimedia.org/wiki/File:Girl_Camera_(Unsplash).jpg) |
| `walk-home.webp` | [Music headphones](https://commons.wikimedia.org/wiki/File:Music_Headphones_(Unsplash).jpg) |
| `toy-camera.webp` | [Vintage camera](https://commons.wikimedia.org/wiki/File:Vintage_Camera_(Unsplash).jpg), cut out |

Archivo uses the SIL Open Font License. The licence file is beside the font.
