# Sections

Tested sections for the home and product detail pages. They use the colors of `look.css`. Copy one, then change its layout to fit your idea. Each needs both files, `sections/<type>.html` and `sections/<type>.json`.

Commera Standard also has these, ready to use in a layout without new files: `featured_products` (settings `title`, `link_label`, `link_url`, `source` newest, on_sale, collection, or hand_picked, and `collection`), `collection_tiles` (empty until it has `tile` blocks, so prefer `mosaic`), `image_with_text`, `product_list` (the whole catalog with filters, only for a store like look 5), and `newsletter`.

## statement

A quiet first section: large type, with a photo beside it when there is one.

```jinja
{% set settings = section.settings %}
<section class="section-x pt-4 md:pt-8">
	<div class="grid gap-8 md:gap-12 {{ 'items-end lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]' if settings.image else 'border-b border-outline-gray-2 pb-10 pt-8 md:pb-16 md:pt-16' }}">
		<div class="animate-rise {{ 'max-lg:order-2 lg:pb-10' if settings.image else 'grid gap-8 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] lg:items-end' }}">
			<h1 class="display max-w-[14ch]"><bdi>{{ settings.heading | e }}</bdi></h1>
			<div class="{{ 'mt-6' if settings.image }}">
				{% if settings.text %}<p dir="auto" class="max-w-[42ch] text-p-xl text-ink-gray-6">{{ settings.text | e }}</p>{% endif %}
				{% if settings.button_label %}<a href="{{ url(settings.button_url or '/products') | e }}" class="button-primary mt-6"><bdi>{{ settings.button_label | e }}</bdi></a>{% endif %}
			</div>
		</div>
		{% if settings.image %}<img src="{{ settings.image | e }}" alt="{{ settings.alt | e }}" fetchpriority="high" class="media aspect-[4/5] max-h-[80svh] w-full rounded-2xl object-cover max-lg:aspect-[4/3]">{% endif %}
	</div>
</section>
```

```json
{
	"name": "Statement",
	"category": "Banners",
	"settings": [
		{ "id": "heading", "type": "text", "label": "Heading", "default": "" },
		{ "id": "text", "type": "textarea", "label": "Text", "default": "" },
		{ "id": "button_label", "type": "text", "label": "Button label", "default": "Shop all" },
		{ "id": "button_url", "type": "url", "label": "Button link", "default": "" },
		{ "id": "image", "type": "image", "label": "Photo", "default": "" },
		{ "id": "alt", "type": "text", "label": "Photo description", "default": "" }
	],
	"blocks": {},
	"max_blocks": 0
}
```

## cover

A louder first section: large type on a strong color, with two products of the store beside it. Use it for a festival, a sale, or a bold brand, and when there is no photo. `pattern` adds a quiet row of arches or dots along the bottom edge.

```jinja
{% set settings = section.settings %}
{% set products = commera.catalog.list_products(collection=settings.collection or None, page_size=2, include_facets=False).products if not settings.collection or commera.catalog.get_collection(settings.collection) else [] %}
<section class="section-x relative overflow-hidden {{ 'bg-accent text-on-accent' if settings.color == 'accent' else 'bg-plate text-on-plate' }}">
	{% if settings.pattern in ('arches', 'dots') %}
	<div aria-hidden="true" class="absolute inset-x-0 bottom-0 {{ 'h-10 bg-[radial-gradient(circle_at_50%_100%,currentColor_0_1.1rem,transparent_1.15rem_1.45rem,currentColor_1.5rem_1.6rem,transparent_1.65rem)] bg-[length:4rem_2.5rem] opacity-25' if settings.pattern == 'arches' else 'h-20 bg-[radial-gradient(currentColor_0.14rem,transparent_0.16rem)] bg-[length:1.25rem_1.25rem] opacity-30' }}"></div>
	{% endif %}
	<div class="relative grid gap-10 py-12 md:py-20 {{ 'lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] lg:items-center lg:gap-16' if products }}">
		<div class="animate-rise">
			<h1 class="display max-w-[12ch]"><bdi>{{ settings.heading | e }}</bdi></h1>
			{% if settings.text %}<p dir="auto" class="mt-6 max-w-[40ch] text-p-xl">{{ settings.text | e }}</p>{% endif %}
			{% if settings.button_label %}<a href="{{ url(settings.button_url or '/products') | e }}" class="button mt-8 border border-current hover:opacity-75"><bdi>{{ settings.button_label | e }}</bdi></a>{% endif %}
		</div>
		{% if products %}
		<div class="grid grid-cols-2 gap-3 pb-10 md:gap-5">
			{% for product in products %}
			<a href="{{ commera.format.product_url(product.handle) | e }}" class="group block {{ 'translate-y-8' if loop.last and not loop.first }}">
				<span class="block overflow-hidden rounded-2xl bg-surface-gray-2"><img src="{{ commera.format.image_url(product.image, 800) | e }}" alt="{{ product.title | e }}" class="aspect-[3/4] w-full object-cover object-top transition-transform duration-300 motion-safe:group-hover:scale-[1.03]"></span>
			</a>
			{% endfor %}
		</div>
		{% endif %}
	</div>
</section>
```

```json
{
	"name": "Cover",
	"category": "Banners",
	"settings": [
		{ "id": "heading", "type": "text", "label": "Heading", "default": "" },
		{ "id": "text", "type": "textarea", "label": "Text", "default": "" },
		{ "id": "button_label", "type": "text", "label": "Button label", "default": "Shop all" },
		{ "id": "button_url", "type": "url", "label": "Button link", "default": "" },
		{ "id": "collection", "type": "collection", "label": "Products from", "default": "" },
		{ "id": "color", "type": "select", "label": "Color", "options": ["deep", "accent"], "default": "deep" },
		{ "id": "pattern", "type": "select", "label": "Pattern", "options": ["none", "arches", "dots"], "default": "none" }
	],
	"blocks": {},
	"max_blocks": 0
}
```

## mosaic

Collections of the store: one large tile and two small ones. Set `first`, `second`, and `third` to the `route_slug` of the store's most important collections (`read_records` on `Commera Collection`, fields `title` and `route_slug`). When all are empty, it takes the first three in the alphabet that have products. A collection without a photo shows one of its products.

```jinja
{% set found = namespace(tiles=[]) %}
{% set settings = section.settings %}
{% set chosen = [settings.first, settings.second, settings.third] | select | list %}
{% set handles = chosen or commera.catalog.list_collections(menu_only=False) | map(attribute="handle") | list %}
{% for handle in handles[:9] if found.tiles | length < 3 %}
{% set collection = commera.catalog.get_collection(handle) %}
{% set products = commera.catalog.list_products(collection=handle, page_size=3, include_facets=False).products if collection %}
{% if products %}{% set found.tiles = found.tiles + [{"title": collection.title, "handle": handle, "photo": collection.image or products[found.tiles | length % products | length].image}] %}{% endif %}
{% endfor %}
{% set tiles = found.tiles %}
{% if tiles %}
<section class="section-x section-top">
	{% if section.settings.title %}<h2 class="section-title mb-6 md:mb-10"><bdi>{{ section.settings.title | e }}</bdi></h2>{% endif %}
	<div class="grid grid-cols-2 gap-3 md:gap-5 {{ 'md:grid-cols-[2fr_1fr]' if tiles | length == 3 }}">
		{% for tile in tiles %}
		{% set lead = loop.first and tiles | length != 2 %}
		<a href="{{ url('/products?category=' ~ (tile.handle | urlencode)) | e }}" class="group relative flex min-h-48 items-end overflow-hidden rounded-2xl {{ 'max-md:col-span-2 max-md:min-h-80 md:row-span-2 md:min-h-[36rem]' if lead else 'md:min-h-[17rem]' }} {{ 'bg-plate text-on-plate' if loop.first else 'bg-accent text-on-accent' }}">
			{% if tile.photo %}
			<img src="{{ commera.format.image_url(tile.photo, 1200) | e }}" alt="" loading="lazy" class="absolute inset-0 size-full object-cover object-top transition-transform duration-300 motion-safe:group-hover:scale-[1.03]">
			<span aria-hidden="true" class="absolute inset-0 bg-linear-to-t from-black/75 via-black/20 to-transparent"></span>
			{% endif %}
			<span class="relative p-4 font-heading leading-tight md:p-7 {{ 'text-7xl md:text-10xl' if lead else 'text-4xl md:text-6xl' }} {{ 'text-white' if tile.photo }}"><bdi>{{ tile.title | e }}</bdi></span>
		</a>
		{% endfor %}
	</div>
</section>
{% endif %}
```

```json
{
	"name": "Collection mosaic",
	"category": "Collections",
	"settings": [
		{ "id": "title", "type": "text", "label": "Title", "default": "" },
		{ "id": "first", "type": "collection", "label": "Large tile", "default": "" },
		{ "id": "second", "type": "collection", "label": "Second tile", "default": "" },
		{ "id": "third", "type": "collection", "label": "Third tile", "default": "" }
	],
	"blocks": {},
	"max_blocks": 0
}
```

## band

One message on a full-width color. `color` picks the deep band or the accent.

```jinja
{% set settings = section.settings %}
{% if settings.heading %}
<section class="section-x mt-[var(--section-gap)] py-14 md:py-24 {{ 'bg-accent text-on-accent' if settings.color == 'accent' else 'bg-plate text-on-plate' }}">
	<div class="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] lg:items-end">
		<h2 class="display max-w-[16ch]"><bdi>{{ settings.heading | e }}</bdi></h2>
		<div>
			{% if settings.text %}<p dir="auto" class="max-w-[40ch] text-p-xl">{{ settings.text | e }}</p>{% endif %}
			{% if settings.button_label %}<a href="{{ url(settings.button_url or '/products') | e }}" class="button mt-6 border border-current hover:opacity-75"><bdi>{{ settings.button_label | e }}</bdi></a>{% endif %}
		</div>
	</div>
</section>
{% endif %}
```

```json
{
	"name": "Color band",
	"category": "Banners",
	"settings": [
		{ "id": "heading", "type": "text", "label": "Heading", "default": "" },
		{ "id": "text", "type": "textarea", "label": "Text", "default": "" },
		{ "id": "button_label", "type": "text", "label": "Button label", "default": "" },
		{ "id": "button_url", "type": "url", "label": "Button link", "default": "" },
		{ "id": "color", "type": "select", "label": "Color", "options": ["deep", "accent"], "default": "deep" }
	],
	"blocks": {},
	"max_blocks": 0
}
```

## story

A short text about the store or the product, with a photo when there is one.

```jinja
{% set settings = section.settings %}
{% if settings.text %}
<section class="section-x section-top">
	<div class="grid gap-8 md:gap-16 {{ 'md:grid-cols-2 md:items-center' if settings.image else 'md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]' }}">
		{% if settings.image %}<img src="{{ settings.image | e }}" alt="{{ settings.alt | e }}" loading="lazy" class="media aspect-[4/5] w-full rounded-2xl object-cover">{% endif %}
		<div class="{{ 'space-y-6' if settings.image else 'contents' }}">
			{% if settings.title %}<h2 class="section-title max-w-[16ch]"><bdi>{{ settings.title | e }}</bdi></h2>{% endif %}
			<p dir="auto" class="max-w-[52ch] whitespace-pre-line text-p-2xl text-ink-gray-7 md:text-p-4xl">{{ settings.text | e }}</p>
		</div>
	</div>
</section>
{% endif %}
```

```json
{
	"name": "Story",
	"category": "Text",
	"settings": [
		{ "id": "title", "type": "text", "label": "Title", "default": "" },
		{ "id": "text", "type": "textarea", "label": "Text", "default": "" },
		{ "id": "image", "type": "image", "label": "Photo", "default": "" },
		{ "id": "alt", "type": "text", "label": "Photo description", "default": "" }
	],
	"blocks": {},
	"max_blocks": 0
}
```

## notes

Two to four short facts in a ruled list, such as fabric, delivery, or care. Use only facts you were given.

```jinja
{% if section.blocks %}
<section class="section-x section-top">
	{% if section.settings.title %}<h2 class="section-title mb-6 md:mb-10"><bdi>{{ section.settings.title | e }}</bdi></h2>{% endif %}
	<dl class="border-t border-outline-gray-3">
		{% for note in section.blocks %}
		<div class="grid gap-1 border-b border-outline-gray-2 py-5 md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] md:gap-16 md:py-7"{{ note.editor_attributes }}>
			<dt class="font-heading text-3xl text-ink-gray-9 md:text-4xl"><bdi>{{ note.settings.title | e }}</bdi></dt>
			<dd dir="auto" class="max-w-[60ch] text-p-lg text-ink-gray-6">{{ note.settings.text | e }}</dd>
		</div>
		{% endfor %}
	</dl>
</section>
{% endif %}
```

```json
{
	"name": "Notes",
	"category": "Text",
	"settings": [{ "id": "title", "type": "text", "label": "Title", "default": "" }],
	"blocks": {
		"note": {
			"name": "Note",
			"settings": [
				{ "id": "title", "type": "text", "label": "Title", "default": "" },
				{ "id": "text", "type": "textarea", "label": "Text", "default": "" }
			]
		}
	},
	"max_blocks": 4
}
```

## Product card

Read `components/macros/product_card.html` from the parent, and create your own copy with the same path. Keep its imports, the macro's name and arguments, the link, both images, the badge, the vendor, and `price(product)`. Change classes only:

- **Quiet**: no badge background, centered title in `font-heading text-3xl`, small price.
- **Bold**: a `bg-surface-elevation-1` tile with `p-2`, `object-contain`, title in `font-bold`.
- **Dense**: a `border border-outline-gray-2` card, small text, price first.

For most looks, the parent's card with the new fonts and corners is enough.
