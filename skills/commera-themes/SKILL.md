---
name: commera-themes
description: Creates and changes Commera storefront themes as Desk records, with no Frappe app - sections, page layouts, header, footer, colours, fonts and Tailwind CSS. Use when the user asks for a new store theme or design, a seasonal look, a new homepage section, or a change to how a theme kept in Desk looks.
---

# Commera themes

A theme is a `Shop Theme` record. Its files are `Shop Theme File` records in a folder tree, as in a theme in code. A theme holds only the files it changes. Every other file comes from its parent theme.

## Rules

- **Never make a theme live.** Do not write to `Shop Theme Settings`. Give the user the preview link and let them publish.
- **Change only themes with `is_standard` = 0.** The files of a standard theme are in an app folder. To restyle one of them, create a new theme with it as the parent. Never tick `is_standard`: it moves the files out of Desk into an app.
- **Read the parent's file before you replace it.** Start from its code and keep its buttons, forms, `x-data`, `aria-` attributes and editor attributes. Checkout, cart and account pages stay as the parent has them unless the user asks.
- **Do not create `Theme Layout` records.** They hold what the merchant arranged in the theme editor, and they win over `layouts/*.json`.
- Code is Jinja, JSON and CSS only. There is no Python, and CSS cannot use `@plugin`, `@config` or files outside the theme.
- Every write needs the user's approval. Say what the file changes before you save it.

## Read

All are read-only and run with `call_api` without approval. The prefix is `commera.api.admin.theme_files.`

| Task | API |
|---|---|
| Every file the theme uses, and the theme each one comes from | `get_theme_files(theme)` |
| The code of one file, from the theme or its parent | `get_theme_file(theme, path)` |
| Errors in the finished theme | `check_theme(theme)` |

## Create a theme

1. Agree the look with the user: mood, colours, fonts, homepage sections, and the images they have.
2. Create the `Shop Theme`:
   `{"theme_name": "Diwali", "theme_type": "Sections", "parent_theme": "Commera Standard"}`
   This adds the empty folders, `tailwind.input.css`, `layouts/index.json` and an example section, `sections/rich_text`.
3. Update `tailwind.input.css` with the colours and fonts.
4. Create one `Shop Theme File` for each file: `{"theme", "path", "content"}`. Commera puts it in the folder of its path and adds a folder that is missing, so do not create folders yourself. Save a section's `.json` and `.html` before the layout that uses it.
5. Update `layouts/index.json`.
6. Run `check_theme` and correct what it reports (see Check).
7. Give the user the link `/commera/storefront/theme/<theme name>/editor` and ask them to look at desktop and phone width, in light and dark mode. You cannot see the pages, so do not say that the design looks right.

To change a file later, update its record. Do not add a second record with the same path. Untick `enabled` to go back to the parent's file.

## Files

| Path | Holds |
|---|---|
| `sections/<type>.html` and `sections/<type>.json` | A section and its settings. Both must exist. `<type>` uses letters, numbers and `_`. |
| `layouts/<page>.json` | The sections of a page: `index`, `products`, `product`, `search`, `page`, `header_group`, `footer_group` |
| `components/macros/<name>.html` | Shared pieces, such as `product_card.html` |
| `tailwind.input.css` | Colours, fonts and custom CSS |

For an image or a font, set `file` to its `/files/...` URL and leave `content` empty, for example path `images/hero.webp` or `fonts/nunito.woff2`. Each theme needs its own record for each file that it uses, also when another theme has the same file.

Commera writes `tailwind.output.css` each time an `.html` or `.css` file is saved. Never edit it.

## Section

`sections/offer.json`:

```json
{
	"name": "Offer",
	"category": "Banners",
	"settings": [
		{ "id": "heading", "type": "text", "label": "Heading", "default": "Festive sale" },
		{ "id": "link", "type": "url", "label": "Link", "default": "" }
	],
	"blocks": {
		"tile": {
			"name": "Tile",
			"settings": [{ "id": "image", "type": "image", "label": "Image", "default": "" }]
		}
	},
	"max_blocks": 4
}
```

`sections/offer.html`:

```jinja
<section class="section-x section-top">
	<h2 class="section-title"><bdi>{{ section.settings.heading | e }}</bdi></h2>
	<a href="{{ url(section.settings.link or '/products') | e }}" class="button-primary">{{ _("Shop now") }}</a>
	{% for tile in section.blocks %}
	<div{{ tile.editor_attributes }}>
		{% if tile.settings.image %}<img src="{{ tile.settings.image | e }}" alt="" loading="lazy" class="media rounded-2xl">{% endif %}
	</div>
	{% endfor %}
</section>
```

- Setting types: `text`, `textarea`, `url`, `image`, `number`, `checkbox`, `select` (with `options`), `products`, `collection`.
- For a list of products, copy the `source`, `collection` and `products` settings and `max_products` from `sections/featured_products.json`. Commera then fills `section.products`.
- Put `{{ block.editor_attributes }}` on each block, so that the merchant can click it in the editor.
- Every text that the merchant could want to change is a setting, not fixed text.

## Layout

```json
{
	"sections": [
		{
			"id": "offer",
			"type": "offer",
			"hidden": false,
			"settings": { "heading": "Diwali sale" },
			"blocks": [{ "id": "tile-1", "type": "tile", "settings": {} }]
		}
	]
}
```

Each `id` is unique on the page. Keep the main section on these pages: `main_collection` on `products`, `main_product` on `product`, `main_search` on `search`, `main_page` on `page`.

## Macros

```jinja
{% from "components/macros/product_card.html" import product_card with context %}
{% from "components/macros/image.html" import image with context %}
{% from "components/macros/price.html" import price with context %}
{% from "components/macros/icons.html" import icon %}
```

`product_card(product)`, `image(path, alt, width, class)`, `price(product)`, `icon("right", "size-4")`. Read `components/macros/icons.html` for the icon names.

`commera.*` gives store data: `commera.catalog`, `commera.format.money(amount)`, `commera.format.product_url(handle)`. For a theme image, use `shop_theme_asset_url('images/hero.webp')`.

## CSS

The parent removes Tailwind's default scales. A class outside this list has no effect:

- Corners: `rounded-xs`, `-sm`, `-md`, `-lg`, `-xl`, `-2xl`, `-full`. There is no `rounded-3xl`.
- Text: `text-2xs`, `-xs`, `-sm`, `-base`, `-md`, `-lg`, `-xl`, `-2xl` to `-12xl` (56px). For paragraphs, `text-p-2xs` to `text-p-4xl`.
- Shadows: `shadow-sm`, `shadow-base`, `shadow-md`, `shadow-lg`, `shadow-xl`, `shadow-2xl`.
- Colours: `brand`, `brand-hover`, `on-brand`, `white`, `black`, and the `surface-`, `ink-` and `outline-` scales, such as `bg-surface-gray-2`, `text-ink-gray-9` and `border-outline-gray-2`. There is no `red-500`.
- Fonts: `font-sans` and `font-heading`.
- Ready classes: `section-x` (page margins), `section-top` (space above), `section-title`, `media`, `rich-text`, `link`, `button-primary`, `button-secondary`, `chip`, `pill`, `animate-rise`, `animate-pop`.

Add a colour or a font in `tailwind.input.css`. Keep its first two lines:

```css
@font-face {
	font-family: "Nunito";
	src: url("/files/nunito.woff2") format("woff2");
	font-display: swap;
}

@theme inline {
	--color-berry: var(--berry);
	--font-heading: "Commera Currency Signs", "Nunito", sans-serif;
}

:root {
	--berry: #9b1c3f;
}

[data-theme="dark"] {
	--berry: #f08fae;
}
```

`bg-berry` and `text-berry` then work. To change the parent's greys, set its variables, such as `--surface-base` and `--ink-gray-9`, in the same two blocks. Their names are in the parent's `styles/tokens.css`. Write class names in full. Do not build them from parts, as in `bg-{{ colour }}`.

## Quality

- Write the phone layout first, then add `md:` and `lg:` classes. Decoration must not cover text or buttons at 390px width. Hide it on phones if there is no space.
- Give each colour a dark mode value. Text needs a contrast of 4.5 to 1 in both modes.
- Use `_()` for fixed text, `url()` for store links and `| e` for merchant and shopper values.
- Use `ms-`, `me-`, `ps-`, `pe-`, `start-`, `end-`, `text-start` and `text-end`, not left and right, for Arabic stores.
- Put `aria-hidden="true"` on decoration. Use `motion-safe:` for moving decoration.

## Check

`check_theme` returns:

| Field | What to do |
|---|---|
| `pages` | `Failed` gives the section and its error. Correct the template. `Nothing to preview` means that the store has no product or page to show. |
| `sections_without_schema` | A layout uses a section that has no `.json`. Add it or correct the `type`. |
| `css_built` | `false` means that the server cannot build CSS, so new classes have no styling. Tell the user. |
| `classes_without_css` | The class does not exist. Use one from the CSS list. |
| `files_without_entry` | The code uses a `/files/` URL that this theme has no record for. Add a `Shop Theme File` with that `file`. |

Repeat until `css_built` is `true`, all of the lists are empty and no page has failed.
