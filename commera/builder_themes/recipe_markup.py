"""The markup of Commera's store blocks, in Builder's page markup. Colours come from the text colour
(currentColor, Canvas), so a block fits any theme, light or dark, before it is restyled."""

from textwrap import indent

STYLES = {
	"%pill%": "{display:inline-flex;align-items:center;gap:6px;padding:8px 16px;border:1px solid %line%;"
	"border-radius:999px;font-size:14px;%link%} :hover{border-color:currentColor}",
	"%button%": "{display:inline-flex;align-items:center;justify-content:center;padding:14px 28px;"
	"border:1px solid currentColor;border-radius:999px;background-color:CanvasText;color:Canvas;font:inherit;"
	"font-weight:600;text-decoration:none;cursor:pointer} :hover{opacity:.85} :disabled{opacity:.4;cursor:not-allowed}",
	"%button2%": "{display:inline-flex;align-items:center;justify-content:center;padding:14px 28px;"
	"border:1px solid currentColor;border-radius:999px;background-color:transparent;color:inherit;font:inherit;"
	"font-weight:600;text-decoration:none;cursor:pointer} :hover{background-color:%tint%}",
	"%section%": "{max-width:1200px;margin:0 auto;padding:56px 24px;display:flex;flex-direction:column;gap:28px} "
	"m{padding:40px 16px;gap:20px}",
	"%line%": "color-mix(in srgb, currentColor 16%, transparent)",
	"%tint%": "color-mix(in srgb, currentColor 6%, transparent)",
	"%link%": "text-decoration:none;color:inherit",
	"%muted%": "opacity:.65",
}


def fill(markup: str) -> str:
	"""Put the shared styles in. A style can hold another, so the outer ones go first."""
	for name, value in STYLES.items():
		markup = markup.replace(name, value)
	return markup.strip("\n")


def nest(markup: str, depth: int) -> str:
	return indent(markup.strip("\n"), "  " * depth)


def product_grid(key: str, name: str = "Product grid") -> str:
	"""Product cards for a list of cards: the whole card is the link."""
	return f"""
div repeat({key}) {{display:grid;grid-template-columns:repeat(auto-fill, minmax(220px, 1fr));gap:40px 24px}} m{{grid-template-columns:repeat(2, 1fr);gap:28px 12px}} // {name}
{nest(PRODUCT_CARD, 1)}
"""


PRODUCT_CARD = """
a bind(href=url) {display:flex;flex-direction:column;gap:6px;%link%} // Product card
  div {position:relative;aspect-ratio:4/5;overflow:hidden;border-radius:12px;background-color:%tint%;margin-bottom:6px} // Image frame
    img bind(src=image alt=title) if(image) {width:100%;height:100%;object-fit:cover}
    img [alt=""] bind(src=hover_image) if(hover_image) {position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:0;transition:opacity .3s} :hover{opacity:1}
    span "Sale" if(is_on_sale) {position:absolute;top:10px;left:10px;padding:4px 10px;border-radius:999px;background-color:CanvasText;color:Canvas;font-size:12px;font-weight:600}
    span "Sold out" if(is_sold_out) {position:absolute;top:10px;right:10px;padding:4px 10px;border-radius:999px;background-color:Canvas;color:CanvasText;font-size:12px}
  p bind(text=vendor) if(vendor) {margin:0;font-size:12px;letter-spacing:.06em;text-transform:uppercase;%muted%}
  p bind(text=title) {margin:0;font-weight:500}
  div {display:flex;gap:8px;align-items:baseline}
    span bind(text=price) {font-weight:600}
    span bind(text=compare_at_price) if(is_on_sale) {text-decoration:line-through;font-size:14px;%muted%}
"""

HEADER = """
header {border-bottom:1px solid %line%} // Header
  div {max-width:1200px;margin:0 auto;padding:16px 24px;display:flex;align-items:center;gap:28px} m{padding:12px 16px;flex-wrap:wrap;gap:12px}
    a bind(href=commera.shop.home_url) {display:flex;align-items:center;gap:10px;font-size:18px;font-weight:700;%link%} // Shop name
      img bind(src=commera.shop.logo alt=commera.shop.name) if(commera.shop.logo) {height:32px;width:auto}
      span bind(text=commera.shop.name)
    nav [aria-label=Main] repeat(commera.menu) {display:flex;flex-wrap:wrap;gap:8px 24px;flex:1} m{order:3;flex-basis:100%} // Menu
      div {position:relative;display:flex;align-items:center;gap:4px} // Menu entry
        a bind(href=url text=title) if(url) {%link%} :hover{opacity:.7}
        span bind(text=title) if(is_heading)
        details if(items) {position:relative} // Submenu
          summary [aria-label="Show more"] "▾" {list-style:none;cursor:pointer;padding:0 4px}
          div repeat(items) {position:absolute;top:calc(100% + 8px);left:-12px;z-index:20;min-width:220px;padding:14px;display:flex;flex-direction:column;gap:12px;background-color:Canvas;color:CanvasText;border:1px solid %line%;border-radius:12px}
            div {display:flex;flex-direction:column;gap:6px}
              a bind(href=url text=title) if(url) {font-weight:600;%link%} :hover{opacity:.7}
              span bind(text=title) if(is_heading) {font-weight:600}
              div repeat(items) {display:flex;flex-direction:column;gap:6px;padding-left:10px}
                div
                  a bind(href=url text=title) if(url) {%link%;%muted%} :hover{opacity:1}
                  span bind(text=title) if(is_heading) {%muted%}
    form [method=get role=search] bind(action=commera.shop.search_url) {display:flex} m{flex:1} // Search
      input [type=search name=search placeholder=Search aria-label="Search products"] {width:200px;padding:8px 16px;border:1px solid %line%;border-radius:999px;background-color:transparent;color:inherit;font:inherit} m{width:100%}
    a bind(href=commera.shop.cart_url) {display:flex;align-items:center;gap:6px;font-weight:600;%link%} // Cart link
      span "Cart"
      span [data-commera-cart-count] "0" {min-width:22px;padding:2px 7px;border-radius:999px;background-color:%tint%;font-size:13px;text-align:center}
"""

FOOTER = """
footer {border-top:1px solid %line%;margin-top:64px} // Footer
  div {max-width:1200px;margin:0 auto;padding:48px 24px;display:flex;flex-wrap:wrap;gap:48px} m{padding:40px 16px;gap:32px}
    div {flex:1 1 220px;display:flex;flex-direction:column;gap:8px} // Shop
      p bind(text=commera.shop.name) {margin:0;font-size:18px;font-weight:700}
      p bind(text=commera.shop.description) {margin:0;max-width:320px;%muted%}
    div repeat(commera.footer) {flex:3 1 480px;display:grid;grid-template-columns:repeat(auto-fit, minmax(160px, 1fr));gap:32px} // Footer sections
      div {display:flex;flex-direction:column;gap:10px}
        p bind(text=title) {margin:0;font-weight:600}
        div repeat(links) {display:flex;flex-direction:column;gap:8px}
          a bind(href=url text=title) {%link%;%muted%} :hover{opacity:1}
"""

HERO = """
section {max-width:1200px;margin:0 auto;padding:96px 24px;display:flex;flex-direction:column;align-items:flex-start;gap:20px} m{padding:56px 16px} // Hero
  h1 bind(text=commera.shop.name) {margin:0;font-size:clamp(36px, 6vw, 72px);line-height:1.05;letter-spacing:-.02em}
  p bind(text=commera.shop.description) {margin:0;max-width:560px;font-size:18px;line-height:1.6;%muted%}
  div {display:flex;flex-wrap:wrap;gap:12px}
    a bind(href=commera.shop.products_url) "Shop all" %button%
    a bind(href=commera.shop.sale_url) "Shop the sale" %button2%
"""


def home_products(key: str, title: str, link_key: str, link_text: str, only_with_products: bool) -> str:
	shown = f" if(commera.{key})" if only_with_products else ""
	return f"""
section{shown} %section% // {title}
  div {{display:flex;align-items:baseline;justify-content:space-between;gap:16px}}
    h2 "{title}" {{margin:0;font-size:28px}}
    a bind(href={link_key}) "{link_text}" {{font-weight:600;%link%}} :hover{{opacity:.7}}
{nest(product_grid(f"commera.{key}"), 1)}
"""


COLLECTIONS = """
section if(commera.collections) %section% // Collections
  h2 "Shop by collection" {margin:0;font-size:28px}
  div repeat(commera.collections) {display:grid;grid-template-columns:repeat(auto-fill, minmax(260px, 1fr));gap:24px} m{grid-template-columns:1fr} // Collection grid
    a bind(href=url) {display:flex;flex-direction:column;gap:10px;%link%} // Collection card
      div {aspect-ratio:4/3;overflow:hidden;border-radius:12px;background-color:%tint%} // Image frame
        img bind(src=image alt=title) if(image) {width:100%;height:100%;object-fit:cover}
      p bind(text=title) {margin:0;font-size:18px;font-weight:600}
"""

LISTING_HEADER = """
div {display:flex;flex-direction:column;gap:6px} // Listing header
  h1 bind(text=commera.title) {margin:0;font-size:clamp(28px, 4vw, 44px);letter-spacing:-.01em}
  p {margin:0;%muted%}
    span bind(text=commera.total)
    span " products"
"""

COLLECTION_LINKS = """
nav [aria-label=Collections] repeat(commera.collections) {display:flex;flex-wrap:wrap;gap:8px} // Collection links
  a bind(href=url text=title data-commera-active=is_active) %pill%
"""

SORT = """
div {display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;font-size:14px} // Sort
  span "Sort by" {%muted%}
  div repeat(commera.sort_options) {display:flex;flex-wrap:wrap;gap:8px 16px}
    a bind(href=url text=label data-commera-active=is_active) {%link%} :hover{opacity:.7}
"""

FILTERS = """
aside [aria-label=Filters] {display:flex;flex-direction:column;gap:28px} // Filters
  div if(commera.has_active_filters) {display:flex;flex-direction:column;gap:10px} // Applied filters
    div repeat(commera.active_filters) {display:flex;flex-wrap:wrap;gap:8px}
      a bind(href=url) %pill%
        span bind(text=label)
        span [aria-hidden=true] "✕"
    a bind(href=commera.clear_filters_url) "Clear all" {font-size:14px;text-decoration:underline;color:inherit}
  div repeat(commera.filters) {display:flex;flex-direction:column;gap:28px} // Filter groups
    div {display:flex;flex-direction:column;gap:10px}
      p bind(text=name) {margin:0;font-weight:600}
      div repeat(values) {display:flex;flex-direction:column;gap:8px}
        a bind(href=url data-commera-active=is_active) {display:flex;justify-content:space-between;gap:12px;font-size:14px;%link%} :hover{opacity:.7}
          span bind(text=label)
          span bind(text=count) {%muted%}
"""

PAGINATION = """
nav [aria-label=Pagination] if(commera.pagination.has_pages) {display:flex;align-items:center;justify-content:center;gap:16px;padding-top:16px} // Pagination
  a bind(href=commera.pagination.previous_url) if(commera.pagination.has_previous) "← Previous" {%link%} :hover{opacity:.7}
  div repeat(commera.pagination.pages) {display:flex;gap:4px}
    a bind(href=url text=number data-commera-active=is_current) {min-width:40px;height:40px;display:flex;align-items:center;justify-content:center;border-radius:999px;%link%} :hover{background-color:%tint%}
  a bind(href=commera.pagination.next_url) if(commera.pagination.has_next) "Next →" {%link%} :hover{opacity:.7}
"""

NO_RESULTS = """
div if(commera.is_empty) {padding:64px 24px;display:flex;flex-direction:column;align-items:center;gap:12px;text-align:center;border:1px dashed %line%;border-radius:16px} // No results
  p "No products match" {margin:0;font-size:20px;font-weight:600}
  p "Try another search, or fewer filters." {margin:0;%muted%}
  div {display:flex;flex-wrap:wrap;justify-content:center;gap:12px}
    a bind(href=commera.clear_filters_url) if(commera.has_active_filters) "Clear filters" %button2%
    a bind(href=commera.shop.products_url) "See all products" %button2%
"""

LISTING = f"""
section %section% // Product listing
{nest(LISTING_HEADER, 1)}
{nest(COLLECTION_LINKS, 1)}
  div {{display:grid;grid-template-columns:240px minmax(0, 1fr);gap:48px;align-items:start}} m{{grid-template-columns:1fr;gap:24px}}
{nest(FILTERS, 2)}
    div {{display:flex;flex-direction:column;gap:24px}}
{nest(SORT, 3)}
{nest(NO_RESULTS, 3)}
{nest(product_grid("commera.products"), 3)}
{nest(PAGINATION, 3)}
"""

BREADCRUMB = """
nav [aria-label=Breadcrumb] {display:flex;flex-wrap:wrap;gap:8px;font-size:14px} // Breadcrumb
  a bind(href=commera.shop.products_url) "Shop" {%link%;%muted%} :hover{opacity:1}
  span [aria-hidden=true] "/" if(commera.product.collection) {%muted%}
  a bind(href=commera.product.collection.url text=commera.product.collection.title) if(commera.product.collection) {%link%;%muted%} :hover{opacity:1}
"""

GALLERY = """
div {display:flex;flex-direction:column;gap:12px} // Gallery
  div {aspect-ratio:4/5;overflow:hidden;border-radius:16px;background-color:%tint%} // Image frame
    img bind(src=commera.product.image alt=commera.product.title) if(commera.product.image) {width:100%;height:100%;object-fit:cover}
  div repeat(commera.product.images) {display:grid;grid-template-columns:repeat(5, 1fr);gap:8px} // Thumbnails
    img [alt=""] bind(src=thumbnail) {width:100%;aspect-ratio:1/1;object-fit:cover;border-radius:8px}
"""

BUY_BOX = """
div {display:flex;flex-direction:column;gap:24px} // Buy box
  div {display:flex;flex-direction:column;gap:8px}
    p bind(text=commera.product.vendor) if(commera.product.vendor) {margin:0;font-size:13px;letter-spacing:.06em;text-transform:uppercase;%muted%}
    h1 bind(text=commera.product.title) {margin:0;font-size:clamp(28px, 3vw, 40px);line-height:1.15}
    p bind(text=commera.product.price) {margin:0;font-size:22px;font-weight:600}
    p if(commera.product.review_count) {margin:0;font-size:14px;%muted%} // Rating
      span "★ "
      span bind(text=commera.product.rating)
      span " · "
      span bind(text=commera.product.review_count)
      span " reviews"
  div if(commera.product.colors) {display:flex;flex-direction:column;gap:10px} // Colours
    p bind(text=commera.product.color_label) {margin:0;font-size:14px;font-weight:600}
    div repeat(commera.product.colors) {display:flex;flex-wrap:wrap;gap:8px}
      a bind(href=url text=name data-commera-active=is_selected) %pill%
  div if(commera.product.has_sizes) {display:flex;flex-direction:column;gap:10px} // Sizes
    p "Size" {margin:0;font-size:14px;font-weight:600}
    div repeat(commera.product.sizes) {display:flex;flex-wrap:wrap;gap:8px}
      button [type=button] bind(data-commera-size=variant_id data-available=is_available text=name) {min-width:52px;padding:10px 14px;border:1px solid %line%;border-radius:10px;background-color:transparent;color:inherit;font:inherit;cursor:pointer} :hover{border-color:currentColor} :disabled{opacity:.4;cursor:not-allowed}
  details if(commera.product.is_gift_card) {padding:14px 16px;border:1px solid %line%;border-radius:12px} // Gift card recipient
    summary "Send as a gift" {cursor:pointer;font-size:14px;font-weight:600}
    div {margin-top:14px;display:flex;flex-direction:column;gap:10px}
      label {display:flex;align-items:center;gap:8px;font-size:14px;cursor:pointer}
        input [type=checkbox data-commera-gift-recipient-send-to-recipient]
        span "Email this gift card to a recipient"
      div [data-commera-gift-recipient-fields] {display:flex;flex-direction:column;gap:10px}
        input [type=email placeholder="Recipient email" aria-label="Recipient email" data-commera-gift-recipient-recipient-email] {padding:10px 12px;border:1px solid %line%;border-radius:10px;background-color:transparent;color:inherit;font:inherit}
        input [type=text maxlength=140 placeholder="Recipient name" aria-label="Recipient name" data-commera-gift-recipient-recipient-name] {padding:10px 12px;border:1px solid %line%;border-radius:10px;background-color:transparent;color:inherit;font:inherit}
        textarea [maxlength=250 rows=3 placeholder="Personal message" aria-label="Personal message" data-commera-gift-recipient-recipient-message] {padding:10px 12px;border:1px solid %line%;border-radius:10px;background-color:transparent;color:inherit;font:inherit;resize:vertical}
        input [type=date aria-label="Send on" data-commera-gift-recipient-send-on] {padding:10px 12px;border:1px solid %line%;border-radius:10px;background-color:transparent;color:inherit;font:inherit}
  div if(commera.product.is_available) {display:flex;flex-wrap:wrap;gap:12px} // Buttons
    input [type=number min=1 value=1 data-commera-quantity aria-label=Quantity] {width:76px;padding:12px;border:1px solid %line%;border-radius:999px;background-color:transparent;color:inherit;font:inherit;text-align:center}
    button [type=button] bind(data-commera-add-to-cart=commera.product.default_variant_id) "Add to cart" %button%
    button [type=button] bind(data-commera-buy-now=commera.product.default_variant_id) "Buy now" %button2%
  p if(commera.product.is_sold_out) "Sold out" {margin:0;font-weight:600}
  p [data-commera-cart-message aria-live=polite] {margin:0;min-height:1.5em;font-size:14px}
"""

DESCRIPTION = """
div {display:flex;flex-direction:column;gap:12px} // Description
  h2 "Details" {margin:0;font-size:18px}
  div bind(innerHTML=commera.product.description_html) {line-height:1.7;%muted%}
"""

PRODUCT = f"""
section {{max-width:1200px;margin:0 auto;padding:32px 24px 64px;display:flex;flex-direction:column;gap:24px}} m{{padding:16px 16px 48px}} // Product
{nest(BREADCRUMB, 1)}
  div {{display:grid;grid-template-columns:minmax(0, 1.2fr) minmax(0, 1fr);gap:56px;align-items:start}} m{{grid-template-columns:1fr;gap:28px}}
{nest(GALLERY, 2)}
    div {{display:flex;flex-direction:column;gap:40px;position:sticky;top:24px}} m{{position:static}}
{nest(BUY_BOX, 3)}
{nest(DESCRIPTION, 3)}
"""

RELATED = f"""
section if(commera.related_products) %section% // Related products
  h2 "You may also like" {{margin:0;font-size:24px}}
{nest(product_grid("commera.related_products"), 1)}
"""
