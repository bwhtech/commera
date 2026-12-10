"""Commera's store blocks: Bob builds a theme page from them, and the merchant inserts them from the editor's
Block Templates panel. One source for both, so a block works the same whoever adds it."""

from dataclasses import dataclass

from commera.builder_themes import recipe_markup as markup
from commera.builder_themes.pages import HOME, PRODUCT_DETAIL, PRODUCT_LISTING

ALL_PAGES = (HOME, PRODUCT_LISTING, PRODUCT_DETAIL)


@dataclass
class Recipe:
	name: str
	label: str
	about: str
	source: str
	page_types: tuple = ALL_PAGES
	# a lucide icon for the Block Templates panel
	icon: str = "lucide-layout-template"
	# a whole section of the page, which Bob gets when he names no block
	is_section: bool = False

	@property
	def markup(self) -> str:
		return markup.fill(self.source)

	def get_block(self) -> dict:
		"""The block Builder makes of the markup, as when Bob adds it with edit_page."""
		from builder.ai import markup as builder_markup
		from builder.ai.page_writer import convert_node

		return convert_node(builder_markup.load(self.markup)[0])


HEADER = Recipe(
	"header",
	"Store header",
	"Shop name or logo, the menu with its submenus, search, and the cart link with its count. "
	"Make it a component and embed it on every page.",
	markup.HEADER,
	icon="lucide-panel-top",
	is_section=True,
)


FOOTER = Recipe(
	"footer",
	"Store footer",
	"Shop name and description, and the footer sections with their links. Make it a component.",
	markup.FOOTER,
	icon="lucide-panel-bottom",
	is_section=True,
)


HERO = Recipe(
	"hero",
	"Hero",
	"The shop's name and description, with links to all products and to the sale.",
	markup.HERO,
	(HOME,),
	"lucide-gallery-horizontal",
	is_section=True,
)


NEW_ARRIVALS = Recipe(
	"new_arrivals",
	"New arrivals",
	"The newest products as cards, with a link to all products.",
	markup.home_products("featured_products", "New arrivals", "commera.shop.products_url", "Shop all", False),
	(HOME,),
	"lucide-layout-grid",
	is_section=True,
)


ON_SALE = Recipe(
	"on_sale",
	"On sale",
	"Products on sale as cards. The section hides when nothing is on sale.",
	markup.home_products("sale_products", "On sale", "commera.shop.sale_url", "Shop the sale", True),
	(HOME,),
	"lucide-badge-percent",
	is_section=True,
)


COLLECTIONS = Recipe(
	"collections",
	"Collections",
	"The store's collections as image cards. The section hides when there are none.",
	markup.COLLECTIONS,
	(HOME,),
	"lucide-shapes",
	is_section=True,
)


LISTING = Recipe(
	"product_listing",
	"Product listing",
	"The whole listing: heading, collection links, filters, sort, product cards, a message when "
	"nothing matches, and pagination.",
	markup.LISTING,
	(PRODUCT_LISTING,),
	"lucide-layout-list",
	is_section=True,
)


LISTING_HEADER = Recipe(
	"listing_header",
	"Listing heading",
	"The listing's title and its number of products.",
	markup.LISTING_HEADER,
	(PRODUCT_LISTING,),
	"lucide-heading",
)


COLLECTION_LINKS = Recipe(
	"collection_links",
	"Collection links",
	"A link for each collection; the open one is marked active.",
	markup.COLLECTION_LINKS,
	(PRODUCT_LISTING,),
	"lucide-tags",
)


FILTERS = Recipe(
	"filters",
	"Filters",
	"Filter groups with a link per value (it turns the value on or off), the applied filters, and Clear all.",
	markup.FILTERS,
	(PRODUCT_LISTING,),
	"lucide-list-filter",
)


SORT = Recipe(
	"sort",
	"Sort",
	"A link for each sort order; the current one is marked active.",
	markup.SORT,
	(PRODUCT_LISTING,),
	"lucide-arrow-up-down",
)


PRODUCT_GRID = Recipe(
	"product_grid",
	"Product grid",
	"The listing's products as cards: image, hover image, sale and sold-out badges, vendor, title "
	"and price. The whole card is the link.",
	markup.product_grid("commera.products"),
	(PRODUCT_LISTING,),
	"lucide-layout-grid",
)


NO_RESULTS = Recipe(
	"no_results",
	"No results",
	"A message that shows only when nothing matches the search or filters.",
	markup.NO_RESULTS,
	(PRODUCT_LISTING,),
	"lucide-search-x",
)


PAGINATION = Recipe(
	"pagination",
	"Pagination",
	"Previous and next links when there is such a page, and a link per page number. Hidden when "
	"there is only one page.",
	markup.PAGINATION,
	(PRODUCT_LISTING,),
	"lucide-ellipsis",
)


PRODUCT = Recipe(
	"product",
	"Product",
	"The whole product: breadcrumb, gallery, buy box and description, side by side on a wide screen.",
	markup.PRODUCT,
	(PRODUCT_DETAIL,),
	"lucide-shopping-bag",
	is_section=True,
)


BREADCRUMB = Recipe(
	"breadcrumb",
	"Breadcrumb",
	"A link to all products and to the product's collection.",
	markup.BREADCRUMB,
	(PRODUCT_DETAIL,),
	"lucide-chevrons-right",
)


GALLERY = Recipe(
	"gallery",
	"Gallery",
	"The product's main image and its other images. A product with no photo keeps an empty frame.",
	markup.GALLERY,
	(PRODUCT_DETAIL,),
	"lucide-images",
)


BUY_BOX = Recipe(
	"buy_box",
	"Buy box",
	"Vendor, title, price, rating, colours, sizes, quantity, Add to cart, Buy now and the cart "
	"message. Commera's script runs the buttons from their data-commera-* attributes, disables a "
	"sold-out size and marks the chosen one; a sold-out product shows Sold out instead.",
	markup.BUY_BOX,
	(PRODUCT_DETAIL,),
	"lucide-shopping-cart",
)


DESCRIPTION = Recipe(
	"description",
	"Description",
	"The product's description.",
	markup.DESCRIPTION,
	(PRODUCT_DETAIL,),
	"lucide-align-left",
)


RELATED_PRODUCTS = Recipe(
	"related_products",
	"Related products",
	"Product cards for related products. The section hides when there are none.",
	markup.RELATED,
	(PRODUCT_DETAIL,),
	"lucide-layout-grid",
	is_section=True,
)


RECIPES = {
	recipe.name: recipe
	for recipe in (
		HEADER,
		FOOTER,
		HERO,
		NEW_ARRIVALS,
		ON_SALE,
		COLLECTIONS,
		LISTING,
		LISTING_HEADER,
		COLLECTION_LINKS,
		FILTERS,
		SORT,
		PRODUCT_GRID,
		NO_RESULTS,
		PAGINATION,
		PRODUCT,
		BREADCRUMB,
		GALLERY,
		BUY_BOX,
		DESCRIPTION,
		RELATED_PRODUCTS,
	)
}


def get_recipes(page_type: str) -> list[Recipe]:
	return [recipe for recipe in RECIPES.values() if page_type in recipe.page_types]


TEMPLATE_INDEX = "builder_plugin/src/blockTemplates.json"


def get_template_index() -> list[dict]:
	"""What the editor plugin registers at install, before the blocks load: it keeps a copy in TEMPLATE_INDEX."""
	return [
		{
			"name": recipe.name,
			"label": recipe.label,
			"icon": recipe.icon,
			"page_types": list(recipe.page_types),
		}
		for recipe in RECIPES.values()
	]


def get_block_templates() -> list[dict]:
	"""Every recipe as a block for the editor's Block Templates panel, with the page types it fits."""
	return [
		{
			"name": recipe.name,
			"label": recipe.label,
			"icon": recipe.icon,
			"page_types": list(recipe.page_types),
			"block": recipe.get_block(),
		}
		for recipe in RECIPES.values()
	]
