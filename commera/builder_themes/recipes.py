"""Known-good blocks for a theme page, in Builder's page markup: the bindings and attributes are right, the look is plain.
Bob copies one and styles it, so it does not write a cart button or a filter list from memory."""

from dataclasses import dataclass

from commera.builder_themes.pages import HOME, PRODUCT_DETAIL, PRODUCT_LISTING

ALL_PAGES = (HOME, PRODUCT_LISTING, PRODUCT_DETAIL)
# Where a recipe says {products}, it repeats the page's own product list.
PRODUCT_LISTS = {
	HOME: "commera.featured_products",
	PRODUCT_LISTING: "commera.products",
	PRODUCT_DETAIL: "commera.related_products",
}


@dataclass
class Recipe:
	name: str
	about: str
	markup: str
	page_types: tuple = ALL_PAGES

	def get_markup(self, page_type: str) -> str:
		return self.markup.strip("\n").replace("{products}", PRODUCT_LISTS[page_type])


HEADER = Recipe(
	"header",
	"Shop name, menu with its submenus, search and the cart link with its count. The submenus are plain lists: "
	"style them as dropdowns. Make the header a component and embed it on every page.",
	"""
header {display:flex;align-items:center;justify-content:space-between;gap:24px;padding:16px 24px} // Header
  a bind(href=commera.shop.home_url text=commera.shop.name) {font-weight:600;text-decoration:none;color:inherit}
  nav repeat(commera.menu) {display:flex;gap:20px} // Menu
    div {display:flex;flex-direction:column;gap:6px}
      a bind(href=url text=title) if(url) {text-decoration:none;color:inherit}
      span bind(text=title) if(is_heading)
      div repeat(items) {display:flex;flex-direction:column;gap:4px} // Submenu
        div {display:flex;flex-direction:column;gap:4px}
          a bind(href=url text=title) if(url) {text-decoration:none;color:inherit}
          span bind(text=title) if(is_heading)
          div repeat(items) {display:flex;flex-direction:column;gap:4px}
            div
              a bind(href=url text=title) if(url) {text-decoration:none;color:inherit}
              span bind(text=title) if(is_heading)
  form [method=get] bind(action=commera.shop.search_url) // Search
    input [type=search name=search placeholder=Search aria-label=Search]
  a bind(href=commera.shop.cart_url) {display:flex;gap:6px;text-decoration:none;color:inherit} // Cart link
    span "Cart"
    span [data-commera-cart-count] "0"
""",
)

FOOTER = Recipe(
	"footer",
	"The store's footer sections, each with its links. Make it a component and embed it on every page.",
	"""
footer {padding:32px 24px} // Footer
  div repeat(commera.footer) {display:flex;gap:48px;flex-wrap:wrap} // Footer sections
    div {display:flex;flex-direction:column;gap:8px}
      p bind(text=title) {font-weight:600;margin:0}
      div repeat(links) {display:flex;flex-direction:column;gap:6px}
        a bind(href=url text=title) {text-decoration:none;color:inherit}
""",
)

PRODUCT_GRID = Recipe(
	"product_grid",
	"Product cards for this page's product list: image, vendor, title, price, and the old price when on sale. "
	"The whole card is the link, and a product with no photo keeps its empty frame. For another list, change "
	"the repeat key (commera.sale_products on Home).",
	"""
div repeat({products}) {display:grid;grid-template-columns:repeat(4, 1fr);gap:24px} m{grid-template-columns:repeat(2, 1fr)} // Product grid
  a bind(href=url) {display:flex;flex-direction:column;gap:8px;text-decoration:none;color:inherit} // Product card
    div {aspect-ratio:4/5;background:#f2f2f2} // Image frame
      img bind(src=image alt=title) if(image) {width:100%;height:100%;object-fit:cover}
    p bind(text=vendor) {margin:0;font-size:12px}
    p bind(text=title) {margin:0}
    div {display:flex;gap:8px}
      span bind(text=price)
      span bind(text=compare_at_price) if(is_on_sale) {text-decoration:line-through;opacity:.6}
""",
)

COLLECTIONS = Recipe(
	"collections",
	"The store's collections as image links. A collection with no image keeps its empty frame.",
	"""
div repeat(commera.collections) {display:grid;grid-template-columns:repeat(3, 1fr);gap:24px} m{grid-template-columns:1fr} // Collections
  a bind(href=url) {display:flex;flex-direction:column;gap:8px;text-decoration:none;color:inherit}
    div {aspect-ratio:1/1;background:#f2f2f2} // Image frame
      img bind(src=image alt=title) if(image) {width:100%;height:100%;object-fit:cover}
    p bind(text=title) {margin:0}
""",
	(HOME,),
)

GALLERY = Recipe(
	"gallery",
	"The product's main image and a row of its images. A product with no photo keeps its empty frame.",
	"""
div {display:flex;flex-direction:column;gap:12px} // Gallery
  div {aspect-ratio:4/5;background:#f2f2f2} // Image frame
    img bind(src=commera.product.image alt=commera.product.title) if(commera.product.image) {width:100%;height:100%;object-fit:cover}
  div repeat(commera.product.images) {display:flex;gap:8px} // Thumbnails
    img [alt=""] bind(src=thumbnail) {width:72px;aspect-ratio:1/1;object-fit:cover}
""",
	(PRODUCT_DETAIL,),
)

BUY_BOX = Recipe(
	"buy_box",
	"Vendor, title, price, colours, sizes, add to cart, buy now and the cart message. Commera's script runs the "
	"buttons from their data-commera-* attributes: keep those bindings, and add no script for them. Style the "
	'chosen size with a page CSS rule on [data-commera-size][aria-pressed="true"]. The script disables a '
	"sold-out size, from its data-available binding.",
	"""
div {display:flex;flex-direction:column;gap:16px} // Buy box
  p bind(text=commera.product.vendor) {margin:0;font-size:12px}
  h1 bind(text=commera.product.title) {margin:0}
  p bind(text=commera.product.price) {margin:0}
  div repeat(commera.product.colors) {display:flex;gap:8px} // Colours
    a bind(href=url text=name) {text-decoration:none;color:inherit}
  div repeat(commera.product.sizes) if(commera.product.has_sizes) {display:flex;gap:8px;flex-wrap:wrap} // Sizes
    button [type=button] bind(data-commera-size=variant_id data-available=is_available text=name) {padding:8px 12px;cursor:pointer} :disabled{opacity:.4;cursor:not-allowed}
  button [type=button] bind(data-commera-add-to-cart=commera.product.default_variant_id) "Add to cart" {padding:12px 16px;cursor:pointer}
  button [type=button] bind(data-commera-buy-now=commera.product.default_variant_id) "Buy now" {padding:12px 16px;cursor:pointer}
  p [data-commera-cart-message aria-live=polite] {margin:0;min-height:1.5em}
  div bind(innerHTML=commera.product.description_html) // Description
""",
	(PRODUCT_DETAIL,),
)

LISTING_HEADER = Recipe(
	"listing_header",
	"The listing's heading, its collection links and the sort links.",
	"""
div {display:flex;flex-direction:column;gap:12px} // Listing header
  h1 bind(text=commera.title) {margin:0}
  div repeat(commera.collections) {display:flex;gap:16px;flex-wrap:wrap} // Collection links
    a bind(href=url text=title) {text-decoration:none;color:inherit}
  div repeat(commera.sort_options) {display:flex;gap:16px;flex-wrap:wrap} // Sort
    a bind(href=url text=label) {text-decoration:none;color:inherit}
""",
	(PRODUCT_LISTING,),
)

FILTERS = Recipe(
	"filters",
	"Filter groups with a link for each value (the link turns the value on or off), the applied filters, and "
	"a clear link.",
	"""
aside {display:flex;flex-direction:column;gap:20px} // Filters
  div repeat(commera.active_filters) {display:flex;gap:8px;flex-wrap:wrap} // Applied filters
    a bind(href=url text=label) {text-decoration:none;color:inherit}
  a bind(href=commera.clear_filters_url) if(commera.has_active_filters) "Clear filters"
  div repeat(commera.filters) {display:flex;flex-direction:column;gap:20px} // Filter groups
    div {display:flex;flex-direction:column;gap:8px}
      p bind(text=name) {font-weight:600;margin:0}
      div repeat(values) {display:flex;flex-direction:column;gap:6px}
        a bind(href=url) {display:flex;justify-content:space-between;text-decoration:none;color:inherit}
          span bind(text=label)
          span bind(text=count)
""",
	(PRODUCT_LISTING,),
)

PAGINATION = Recipe(
	"pagination",
	"Previous and next links, shown only when there is such a page, and a link for each page number.",
	"""
nav {display:flex;align-items:center;justify-content:center;gap:16px} // Pagination
  a bind(href=commera.pagination.previous_url) if(commera.pagination.has_previous) "Previous"
  div repeat(commera.pagination.pages) {display:flex;gap:8px} // Page numbers
    a bind(href=url text=number) {text-decoration:none;color:inherit}
  a bind(href=commera.pagination.next_url) if(commera.pagination.has_next) "Next"
""",
	(PRODUCT_LISTING,),
)

RECIPES = {
	recipe.name: recipe
	for recipe in (
		HEADER,
		FOOTER,
		PRODUCT_GRID,
		COLLECTIONS,
		GALLERY,
		BUY_BOX,
		LISTING_HEADER,
		FILTERS,
		PAGINATION,
	)
}


def get_recipes(page_type: str) -> list[Recipe]:
	return [recipe for recipe in RECIPES.values() if page_type in recipe.page_types]
