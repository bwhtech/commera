from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

import frappe

from commera.api.storefront.collections import get_collection, get_collections
from commera.api.storefront.products import get_product, get_products
from commera.api.storefront.shop import (
	get_localization,
	get_page,
	get_shop,
	get_sitemap,
	get_storefront_url,
	list_countries,
	list_pages,
)
from commera.catalog import grid as product_grid
from commera.catalog.collection_products import add_category_collection, add_collection_products
from commera.commera.doctype.commera_menu.commera_menu import create_entry
from commera.localization import register
from commera.sdk import catalog, shop
from commera.sdk.shop import get_menu_link
from commera.sdk.types import (
	Collection,
	ContentPageLink,
	Country,
	Localization,
	Product,
	ProductCard,
	ProductPage,
	ProductVariant,
	Shop,
)
from commera.shop_themes.sections import get_section_products
from commera.shop_themes.theme_resolver import load_page_controller
from commera.storefront.shop_data import find_menu_root, get_storefront_menu
from commera.tests import make_test_configurator, pick_test_menu
from commera.tests.test_content_translation import use_storefront_language
from commera.tests.test_localization import set_storefront_languages, use_storefront_languages
from commera.tests.test_product_details import ProductDetailPriceTestCase
from commera.www.sitemap_segment import get_urls_per_page


def get_shopper_messages() -> list[str]:
	return [entry.message for entry in frappe.get_message_log()]


class TestStorefrontApi(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.collection = self.make_collection()

	def make_collection(self) -> str:
		frappe.local.commera_storefront_menu = None
		self.addCleanup(setattr, frappe.local, "commera_storefront_menu", None)
		return frappe.db.get_value(
			"Commera Collection", add_category_collection(self.item_group), "route_slug"
		)

	def assert_shape(self, result: dict, shape):
		self.assertEqual(set(result), shape.__required_keys__ | shape.__optional_keys__)

	def test_shopper_reads_have_exactly_their_declared_keys(self):
		route = self.make_priced_variant("SHAPE", default_rate=40, sale_rate=30)
		page = catalog.list_products(collection=self.collection)
		product = catalog.get_product(route)

		self.assert_shape(page, ProductPage)
		self.assert_shape(page["products"][0], ProductCard)
		self.assert_shape(product, Product)
		self.assert_shape(product["variants"][0], ProductVariant)
		self.assert_shape(catalog.list_collections(menu_only=False)[0], Collection)
		self.assert_shape(shop.get_shop(), Shop)

	def test_countries_are_listed_by_title_with_the_record_name_an_address_stores(self):
		countries = list_countries()

		self.assert_shape(countries[0], Country)
		self.assertIn({"name": "India", "title": "India"}, countries)
		self.assertEqual(countries, sorted(countries, key=lambda country: country["title"]))
		names = [country["name"] for country in countries]
		self.assertEqual(frappe.db.count("Country", {"name": ("in", names)}), len(names))

	def test_a_product_lists_its_sizes_as_variants_with_sale_and_list_prices(self):
		route = self.make_priced_variant("API", default_rate=100, sale_rate=80)

		product = get_product(route)

		self.assertEqual(product["handle"], route)
		self.assertEqual(product["price"], 80)
		self.assertEqual(
			[
				(variant["title"], variant["price"], variant["compare_at_price"])
				for variant in product["variants"]
			],
			[("M", 80, 100)],
		)
		self.assertEqual(
			product["collection"]["handle"],
			self.collection,
		)

	def test_a_variant_without_stock_is_not_available(self):
		route = self.make_priced_variant("NOSTOCK", default_rate=50)

		product = get_product(route)

		self.assertFalse(product["variants"][0]["available"])
		self.assertFalse(product["available"])

	def test_an_unpublished_product_is_not_found(self):
		route = self.make_priced_variant("HIDDEN", default_rate=50)
		frappe.db.set_value("Style Attribute Variant", {"route": route}, "is_published", 0)

		with self.assertRaises(frappe.DoesNotExistError):
			get_product(route)

	def test_an_unknown_product_is_not_found_without_naming_the_doctype(self):
		frappe.local.message_log = []

		with self.assertRaisesRegex(frappe.DoesNotExistError, "^Product no-such-product not found$"):
			get_product("no-such-product")

		self.assertEqual(get_shopper_messages(), ["Product no-such-product not found"])

	def test_a_missing_record_reaches_the_shopper_as_a_message(self):
		missing_reads = [
			("Collection no-such-collection not found", lambda: get_collection("no-such-collection")),
			(
				"Collection no-such-collection not found",
				lambda: get_products(collection="no-such-collection"),
			),
			("Page no-such-page not found", lambda: get_page("no-such-page")),
		]
		for message, read in missing_reads:
			with self.subTest(message=message):
				frappe.local.message_log = []
				with self.assertRaises(frappe.DoesNotExistError):
					read()
				self.assertEqual(get_shopper_messages(), [message])

	def test_a_section_on_a_missing_collection_shows_nothing_and_no_message(self):
		frappe.local.message_log = []
		settings = frappe._dict(source="collection", collection="no-such-collection")

		self.assertEqual(get_section_products(settings, 4), [])
		self.assertEqual(frappe.local.message_log, [])

	def test_facets_are_cached_for_each_filter_set(self):
		with patch("commera.sdk.catalog.get_listing_facet_counts", return_value={}) as count_facets:
			get_products(collection=self.collection, brands="No Brand")
			get_products(collection=self.collection, brands="No Brand", page=2)
			get_products(collection=self.collection, brands="Other Brand")

		self.assertEqual(count_facets.call_count, 2)

	def test_a_collection_lists_only_its_own_products(self):
		route = self.make_priced_variant("LISTED", default_rate=30, sale_rate=20)

		result = get_products(collection=self.collection)

		self.assertEqual([card["handle"] for card in result["products"]], [route])
		self.assertEqual(result["total"], 1)
		self.assertEqual(
			(result["products"][0]["price"], result["products"][0]["compare_at_price"]), (20, 30)
		)

	def test_facets_count_the_products_of_each_value(self):
		brands = [f"Brand A {self.suffix}", f"Brand B {self.suffix}"]
		colors = []
		for label, brand in zip(("FACETA", "FACETB"), brands, strict=True):
			route = self.make_priced_variant(label, default_rate=10)
			variant, color = frappe.db.get_value(
				"Style Attribute Variant", {"route": route}, ["name", "attribute_value"]
			)
			# make_variant gives every product the configurator's item style, so each gets its own here.
			item_code = frappe.db.get_value("Color Size Item", {"parent": variant}, "item_code")
			frappe.db.set_value("Style Attribute Variant", variant, "item_style", item_code)
			frappe.db.set_value("Item", item_code, "brand", brand)
			colors.append(color)
		collection = self.collection

		facets = get_products(collection=collection)["facets"]

		self.assertEqual(facets["brands"], [{"value": brand, "count": 1} for brand in brands])
		self.assertEqual(
			sorted(facets["colors"], key=lambda color: color["value"]),
			[{"value": color, "count": 1} for color in sorted(colors)],
		)
		self.assertEqual(facets["sizes"], [{"value": "M", "count": 2}])

		# A brand narrows the other facets but not its own, so the shopper can still widen the selection.
		narrowed = get_products(collection=collection, brands=brands[0])["facets"]

		self.assertEqual([brand["value"] for brand in narrowed["brands"]], brands)
		self.assertEqual(narrowed["colors"], [{"value": colors[0], "count": 1}])
		self.assertEqual(narrowed["sizes"], [{"value": "M", "count": 1}])

	def test_picked_product_cards_keep_the_picked_order(self):
		routes = [self.make_priced_variant(label, default_rate=30) for label in ("FIRST", "SECOND")]
		names = [frappe.db.get_value("Style Attribute Variant", {"route": route}) for route in routes]

		cards = catalog.get_product_cards_for([names[1], names[0]])

		self.assertEqual([card["handle"] for card in cards], [routes[1], routes[0]])
		self.assertEqual(cards[0]["product_type"], self.item_group)

	def test_an_arabic_translation_titles_the_card_and_the_product_page(self):
		set_storefront_languages("en", published=("en", "ar"))
		route = self.make_priced_variant("ARABIC", default_rate=30)
		name = frappe.db.get_value("Style Attribute Variant", {"route": route})
		register("Style Attribute Variant", name, "display_name", "ar", "قميص تجريبي")

		use_storefront_language(self, "ar")
		self.assertEqual(catalog.get_product_cards_for([name])[0]["title"], "قميص تجريبي")
		self.assertEqual(catalog.get_product(route)["title"], "قميص تجريبي")
		use_storefront_language(self, "en")
		self.assertNotEqual(catalog.get_product_cards_for([name])[0]["title"], "قميص تجريبي")

	def test_every_sort_breaks_ties_by_name(self):
		sql = frappe.db.sql
		for sort_by in catalog.SORT_KEYS:
			with self.subTest(sort_by=sort_by), patch.object(frappe.db, "sql", wraps=sql) as run:
				product_grid.get_product_list_qb(page_length=2, sort_by=sort_by)
				listing = 'FROM "tabStyle Attribute Variant" LEFT JOIN "tabItem"'
				query = next(
					str(call.args[0]).replace("`", '"')
					for call in run.call_args_list
					if listing in str(call.args[0]).replace("`", '"')
				)
				self.assertRegex(query, r'"tabStyle Attribute Variant"\."name" ASC LIMIT')

	def test_an_unknown_sort_is_refused(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Sort must be one of"):
			get_products(sort="random")

	def test_a_collection_is_an_enabled_menu_tab(self):
		create_entry(
			pick_test_menu(self),
			"Details Tab",
			"Collection",
			frappe.db.get_value("Commera Collection", {"route_slug": self.collection}),
		)
		self.assertEqual(get_collection(self.collection)["title"], self.item_group)
		self.assertIn(self.collection, [collection["handle"] for collection in get_collections()])

		frappe.db.set_value("Commera Collection", {"route_slug": self.collection}, "enabled", 0)
		frappe.local.commera_storefront_menu = None
		with self.assertRaises(frappe.DoesNotExistError):
			get_collection(self.collection)
		with self.assertRaises(frappe.DoesNotExistError):
			get_products(collection=self.collection)

	def test_a_collection_without_products_lists_none(self):
		self.make_priced_variant("ALLTAB", default_rate=10)
		empty = frappe.new_doc("Commera Collection")
		empty.title = f"Details Empty {self.suffix}"
		empty.insert(ignore_permissions=True)

		self.assertEqual(get_products(collection=empty.route_slug)["total"], 0)

	def test_imported_collection_links_list_their_collections_products(self):
		parent = self.make_named_item_group(
			f"Details Collections {self.suffix}", "All Item Groups", is_group=1
		)
		routes, configurators = {}, []
		for label in ("PICKS", "CLOTHING"):
			self.item_group = self.make_named_item_group(f"Details {label} {self.suffix}", parent)
			self.configurator = make_test_configurator(self.item_group)
			routes[self.item_group] = self.make_priced_variant(label, default_rate=10)
			configurators.append(self.configurator)
		parent_collection = add_category_collection(parent)
		add_collection_products({parent_collection: configurators})
		menu = pick_test_menu(self)
		tab_entry = create_entry(menu, parent, "Collection", parent_collection)
		for item_group in routes:
			create_entry(tab_entry.name, item_group, "Item Group", [item_group])
		frappe.local.commera_storefront_menu = None
		tab = find_menu_root(get_storefront_menu(), parent)
		list_controller = load_page_controller(
			[frappe.get_app_path("commera", "themes", "commera_standard")], "pages/products/list.html"
		)

		expected_by_href = {tab["href"]: list(routes.values())}
		for child in tab["children"]:
			expected_by_href[child["href"]] = [routes[item_group] for item_group in child["item_groups"]]
		self.assertEqual(len(expected_by_href), 3)
		for href, expected in expected_by_href.items():
			frappe.local.form_dict = frappe._dict(parse_qsl(urlsplit(href).query))
			context = frappe._dict()
			list_controller.get_context(context)

			with self.subTest(href=href):
				self.assertCountEqual([card["handle"] for card in context.listing["products"]], expected)

	def make_named_item_group(self, name, parent, is_group=0):
		item_group = frappe.new_doc("Item Group")
		item_group.item_group_name = name
		item_group.custom_displayname = name
		item_group.parent_item_group = parent
		item_group.is_group = is_group
		item_group.insert()
		return item_group.name

	def test_the_sitemap_leaves_out_noindex_products(self):
		shown = self.make_priced_variant("INDEXED", default_rate=10)
		hidden = self.make_priced_variant("NOINDEX", default_rate=10)
		frappe.db.set_value("Style Attribute Variant", {"route": hidden}, "noindex", 1)

		handles = [row["handle"] for row in get_sitemap()["products"]]

		self.assertIn(shown, handles)
		self.assertNotIn(hidden, handles)

	def test_the_sitemap_pages_each_kind_and_counts_its_handles(self):
		self.make_priced_variant("PAGEA", default_rate=10)
		self.make_priced_variant("PAGEB", default_rate=10)
		total = frappe.db.count("Style Attribute Variant", {"is_published": 1, "noindex": 0})

		first = get_sitemap()
		with patch("commera.sdk.shop.get_urls_per_page", return_value=1):
			second_page = get_sitemap(kind="products", page=2)

		self.assertEqual(set(first), {"products", "collections", "pages", "total", "page", "page_size"})
		self.assertEqual((first["page"], first["page_size"]), (1, get_urls_per_page()))
		self.assertEqual(first["total"]["products"], total)
		self.assertEqual(first["total"]["collections"], len(first["collections"]))
		self.assertEqual(set(second_page), {"products", "total", "page", "page_size"})
		self.assertEqual(second_page["total"], {"products": total})
		self.assertEqual(second_page["products"], first["products"][1:2])

	def test_the_sitemap_lists_published_pages_and_collections_by_handle(self):
		page = frappe.get_doc(
			{
				"doctype": "Shop Web Page",
				"route": f"about-{self.suffix.lower()}",
				"content": "About",
				"published": 1,
			}
		).insert(ignore_permissions=True, set_name=f"About {self.suffix}")

		sitemap = get_sitemap()

		self.assertIn(page.route, [row["handle"] for row in sitemap["pages"]])
		self.assertIn(self.collection, [row["handle"] for row in sitemap["collections"]])

	def test_an_unknown_sitemap_kind_is_refused(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Sitemap kind must be one of"):
			get_sitemap(kind="brands")

	def test_a_draft_page_is_not_found(self):
		page = frappe.get_doc(
			{
				"doctype": "Shop Web Page",
				"route": f"draft-{self.suffix.lower()}",
				"content": "Draft",
				"published": 0,
			}
		).insert(ignore_permissions=True, set_name=f"Draft {self.suffix}")

		with self.assertRaises(frappe.DoesNotExistError):
			get_page(page.route)

	def test_list_pages_lists_only_published_pages_by_title(self):
		for title, published in (("Returns", 1), ("Draft", 0), ("About", 1)):
			frappe.get_doc(
				{
					"doctype": "Shop Web Page",
					"route": f"{title.lower()}-{self.suffix.lower()}",
					"meta_title": f"{title} {self.suffix}",
					"content": title,
					"published": published,
				}
			).insert(ignore_permissions=True, set_name=f"{title} page {self.suffix}")

		pages = [page for page in list_pages() if page["handle"].endswith(self.suffix.lower())]
		self.assertEqual(
			[(page["handle"], page["title"]) for page in pages],
			[
				(f"about-{self.suffix.lower()}", f"About page {self.suffix}"),
				(f"returns-{self.suffix.lower()}", f"Returns page {self.suffix}"),
			],
		)
		self.assertEqual(set(pages[0]), ContentPageLink.__required_keys__)

	def test_a_page_reads_in_the_request_language(self):
		use_storefront_languages(self, "en", published=("en", "ar"))
		for arabic, expected in (("<p>سياسة</p>", "<p>سياسة</p>"), ("", "<p>Policy</p>")):
			page = frappe.get_doc(
				{
					"doctype": "Shop Web Page",
					"route": f"policy-{len(arabic)}-{self.suffix.lower()}",
					"content": "<p>Policy</p>",
					"published": 1,
				}
			).insert(ignore_permissions=True, set_name=f"Policy {len(arabic)} {self.suffix}")
			if arabic:
				register("Shop Web Page", page.name, "content", "ar", arabic)
			with self.subTest(arabic=arabic):
				use_storefront_language(self, "ar")
				self.assertEqual(get_page(page.route)["body_html"], expected)
				use_storefront_language(self, "en")
				self.assertEqual(get_page(page.route)["body_html"], "<p>Policy</p>")

	def test_rate_limited_guest_api_whitelists_an_endpoint_for_guests_on_its_method_only(self):
		from commera.api.storefront import auth, cart

		for endpoint, method, other in ((cart.get_cart, "GET", "POST"), (cart.set_lines, "POST", "GET")):
			with self.subTest(endpoint=endpoint.__name__):
				allowed_methods = frappe.allowed_http_methods_for_whitelisted_func[endpoint]
				self.assertIn(endpoint, frappe.guest_methods)
				self.assertIn(method, allowed_methods)
				self.assertNotIn(other, allowed_methods)
		self.assertIn(auth.log_out, frappe.guest_methods)

	def test_rate_limited_guest_api_needs_a_limit(self):
		from commera.api.storefront import rate_limited_guest_api

		with self.assertRaises(TypeError):
			rate_limited_guest_api("POST")

	def test_the_sdk_returns_none_where_the_api_answers_404(self):
		route = self.make_priced_variant("SDKHIDDEN", default_rate=50)
		frappe.db.set_value("Style Attribute Variant", {"route": route}, "is_published", 0)

		self.assertIsNone(catalog.get_product(route))
		self.assertIsNone(catalog.get_collection("no-such-collection"))

	def test_menu_links_name_their_target_and_the_api_adds_storefront_paths(self):
		node = {"link_type": "Item Group", "item_groups": [self.item_group], "parent": "Root"}
		handle = self.collection

		self.assertEqual(get_menu_link(node, handle), ("collection", handle))
		self.assertEqual(
			get_menu_link({"link_type": "Brand", "brand": "K&N", "parent": ""}, handle), ("brand", "K&N")
		)
		self.assertEqual(
			get_menu_link({"link_type": "", "item_groups": [], "parent": ""}, handle), ("collection", handle)
		)
		self.assertEqual(
			get_menu_link({"link_type": "", "item_groups": [], "parent": "Root"}, handle), (None, None)
		)
		self.assertEqual(
			get_storefront_url({"type": "collection", "target": handle}), f"/collections/{handle}"
		)
		self.assertEqual(get_storefront_url({"type": "brand", "target": "K&N"}), "/search?q=K%26N")
		self.assertEqual(get_storefront_url({"type": "all", "target": None}), "/collections/all")

	def test_menu_urls_carry_the_language_prefix_of_the_request(self):
		use_storefront_languages(self, "en", published=("en", "ar"))
		use_storefront_language(self, "ar")

		self.assertEqual(
			get_storefront_url({"type": "collection", "target": self.collection}),
			f"/ar/collections/{self.collection}",
		)
		self.assertEqual(get_storefront_url({"type": "brand", "target": "K&N"}), "/ar/search?q=K%26N")
		self.assertEqual(get_storefront_url({"type": "url", "target": "/en/page/about"}), "/ar/page/about")
		self.assertEqual(
			get_storefront_url({"type": "url", "target": "https://example.com/x"}), "https://example.com/x"
		)
		self.assertEqual(get_storefront_url({"type": "url", "target": "javascript:alert(1)"}), "#")
		self.assertIsNone(get_storefront_url({"type": None, "target": None}))

	def test_the_shop_carries_the_resolved_localization_and_prefixed_menu(self):
		use_storefront_languages(self, "en", published=("en", "ar"))
		create_entry(
			pick_test_menu(self),
			"Details Tab",
			"Collection",
			frappe.db.get_value("Commera Collection", {"route_slug": self.collection}),
		)
		for code, prefix in (("ar", "/ar"), ("en", "")):
			with self.subTest(code):
				use_storefront_language(self, code)
				details = get_shop()

				self.assert_shape(details["localization"], Localization)
				self.assertEqual(details["localization"], get_localization())
				self.assertEqual(details["localization"]["language"]["code"], code)
				self.assertEqual(details["localization"]["root_prefix"], prefix)
				self.assertEqual(
					[language["code"] for language in details["localization"]["available_languages"]],
					["en", "ar"],
				)
				tab = next(item for item in details["menu"] if item["target"] == self.collection)
				self.assertEqual(tab["url"], f"{prefix}/collections/{self.collection}")
