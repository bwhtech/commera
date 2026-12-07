from dataclasses import replace

import frappe
from frappe.tests import IntegrationTestCase

from commera import product_schema, seo
from commera.localization import get_localization, pin_localization
from commera.localization.markets import Market, get_store_country
from commera.product_detail import get_product_detail, get_selected_item
from commera.tests import get_test_configurator, get_test_item

VALID_EAN_13 = "4006381333931"


def size(sku, price, available=True, title=None):
	return {"sku": sku, "size": title or sku, "title": title or sku, "price": price, "available": available}


def build(
	variants=None, reviews=None, price=10, currency="SAR", images=("/files/mug.png",), **variant_fields
):
	return seo.build_product_json_ld(
		{"display_name": "Mug", "route": "mug", **variant_fields},
		{"item_code": "MUG", "brand": "Acme"},
		images=list(images),
		price=price,
		availability="InStock",
		currency=currency,
		variants=variants,
		reviews=reviews,
	)


def set_store_settings(test, **values):
	frappe.db.set_single_value("Commera Settings", values)
	frappe.clear_document_cache("Commera Settings", "Commera Settings")
	test.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")


def make_item(item_code: str) -> str:
	if not frappe.db.exists("Item", item_code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item_code,
				"item_name": item_code,
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True)
	return item_code


def get_colour_configurator() -> str:
	"""A configurator on the Color attribute; an item template takes one configurator only."""
	if not frappe.db.exists("Item Attribute", "Color"):
		frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": "Color",
				"item_attribute_values": [{"attribute_value": "Blue", "abbr": "BLU"}],
			}
		).insert(ignore_permissions=True)
	template = make_item("ZZ Schema Colour Item")
	if name := frappe.db.get_value("Style Attribute Configurator", {"item_template": template}):
		return name
	configurator = {
		"doctype": "Style Attribute Configurator",
		"item_template": template,
		"item_attribute": "Color",
	}
	return frappe.get_doc(configurator).insert(ignore_permissions=True).name


class TestProductGroup(IntegrationTestCase):
	def test_two_sellable_sizes_make_a_product_group(self):
		result = build([size("MUG-S", 10, title="Small"), size("MUG-L", 15, available=False, title="Large")])
		self.assertEqual(result["@type"], "ProductGroup")
		self.assertEqual(result["productGroupID"], "mug")
		self.assertEqual(result["variesBy"], ["https://schema.org/size"])
		small, large = result["hasVariant"]
		self.assertEqual((small["sku"], small["size"], small["name"]), ("MUG-S", "Small", "Mug - Small"))
		self.assertEqual(large["offers"]["price"], "15.00")
		self.assertEqual(large["offers"]["availability"], "https://schema.org/OutOfStock")
		self.assertTrue(small["offers"]["url"].endswith("?size=Small"))
		self.assertEqual(small["url"], small["offers"]["url"])
		self.assertNotIn("offers", result)

	def test_variants_of_a_product_without_images_carry_no_image(self):
		result = build([size("MUG-S", 10), size("MUG-L", 12)], images=())
		self.assertNotIn("image", result["hasVariant"][0])

	def test_a_size_the_market_does_not_price_is_left_out(self):
		result = build([size("MUG-S", 10), size("MUG-L", None)])
		self.assertEqual(result["@type"], "Product")
		self.assertEqual(result["sku"], "MUG-S")
		self.assertEqual(result["offers"]["price"], "10.00")

	def test_the_one_priced_size_sets_the_offer_even_when_another_size_is_selected(self):
		result = build([size("MUG-S", None), size("MUG-L", 15, available=False, title="Large")], price=None)
		self.assertEqual(result["sku"], "MUG-L")
		self.assertEqual(result["size"], "Large")
		self.assertEqual(result["offers"]["price"], "15.00")
		self.assertEqual(result["offers"]["availability"], "https://schema.org/OutOfStock")
		# The bare URL may show the unpriced size.
		self.assertTrue(result["offers"]["url"].endswith("?size=Large"))

	def test_a_product_with_one_size_offers_its_own_url(self):
		result = build([size("MUG-ONE", 10)])
		self.assertNotIn("size", result)
		self.assertEqual(result["offers"]["url"], result["url"])

	def test_a_free_size_gets_no_offer(self):
		self.assertNotIn("offers", build([size("MUG", 0)], price=0))
		result = build([size("MUG-S", 0), size("MUG-L", 12)])
		self.assertEqual((result["@type"], result["sku"]), ("Product", "MUG-L"))
		self.assertNotIn("offers", build(price=0))

	def test_without_sizes_the_product_keeps_its_own_sku(self):
		result = build()
		self.assertEqual((result["@type"], result["sku"]), ("Product", "MUG"))

	def test_each_variant_takes_its_own_gtin(self):
		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"GTIN-{frappe.generate_hash(length=6)}",
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"barcodes": [{"barcode": VALID_EAN_13}],
			}
		).insert(ignore_permissions=True)
		result = build([size(item.name, 10), size("NO-SUCH-ITEM", 12)])
		gtins = [variant.get("gtin") for variant in result["hasVariant"]]
		self.assertEqual(gtins, [VALID_EAN_13, None])

	def test_the_colour_reaches_the_group_and_its_variants(self):
		result = build([size("MUG-S", 10), size("MUG-L", 12)], color="Blue")
		self.assertEqual(result["color"], "Blue")
		self.assertEqual({variant["color"] for variant in result["hasVariant"]}, {"Blue"})


class TestCategory(IntegrationTestCase):
	def test_the_taxonomy_path_is_the_product_category(self):
		path = "Home & Garden > Kitchen & Dining > Tableware > Drinkware > Mugs"
		json_ld = seo.build_product_json_ld(
			{"display_name": "Mug", "route": "mug"},
			{"item_code": "MUG", "custom_product_category": path},
			images=[],
			price=10,
			availability="InStock",
			currency="SAR",
		)
		self.assertEqual(json_ld["category"], path)

	def test_a_product_without_a_category_states_none(self):
		self.assertNotIn("category", build())


class TestColour(IntegrationTestCase):
	def test_only_a_colour_axis_names_a_colour(self):
		self.assertEqual(
			product_schema.get_color({"configurator": get_colour_configurator(), "attribute_value": "Blue"}),
			"Blue",
		)
		scent = {"configurator": get_test_configurator(), "attribute_value": "Lavender"}
		self.assertIsNone(product_schema.get_color(scent))
		self.assertIsNone(product_schema.get_color(None))

	def test_either_spelling_in_any_case_is_a_colour(self):
		for attribute in ("Color", "colour", "COLOR"):
			self.assertTrue(product_schema.is_colour_attribute(attribute), attribute)
		for attribute in ("Scent", "Material", "Title", None):
			self.assertFalse(product_schema.is_colour_attribute(attribute), attribute)


class TestOffer(IntegrationTestCase):
	def test_an_offer_names_the_condition_and_the_seller(self):
		offer = build()["offers"]
		self.assertEqual(offer["itemCondition"], "https://schema.org/NewCondition")
		self.assertEqual(offer["seller"]["@id"], product_schema.get_organization_id())

	def test_the_price_has_the_currency_s_own_decimals(self):
		self.assertEqual(build(price=1.5, currency="KWD")["offers"]["price"], "1.500")

	def test_the_return_window_becomes_a_return_policy(self):
		set_store_settings(self, return_period=14)
		policy = build()["offers"]["hasMerchantReturnPolicy"]
		self.assertEqual(policy["merchantReturnDays"], 14)
		self.assertEqual(policy["applicableCountry"], get_store_country().upper())
		self.assertEqual(
			policy["returnPolicyCategory"], "https://schema.org/MerchantReturnFiniteReturnWindow"
		)

	def test_a_secondary_market_s_policy_names_its_countries(self):
		set_store_settings(self, return_period=14)
		for countries, expected in ((("ae",), "AE"), (("ae", "kw"), ["AE", "KW"])):
			with self.subTest(countries), pin_localization(self.localization_of(countries)):
				policy = build()["offers"]["hasMerchantReturnPolicy"]
				self.assertEqual(policy["applicableCountry"], expected)

	def localization_of(self, countries: tuple[str, ...]):
		localization = get_localization()
		language = localization.language
		market = Market("zz-gulf", "Gulf", True, language, (language,), countries)
		return replace(localization, market=market)

	def test_no_return_window_states_no_policy(self):
		set_store_settings(self, return_period=0)
		self.assertNotIn("hasMerchantReturnPolicy", build()["offers"])


class TestReviewJsonLd(IntegrationTestCase):
	def review(self, reviewer, rating=5, **fields):
		return {"reviewer": reviewer, "rating": rating, "creation": "2026-11-01 10:00:00", **fields}

	def test_named_reviews_are_listed_newest_first_up_to_five(self):
		reviews = [self.review(f"Buyer {number}", review_title="Good", comment="Nice") for number in range(7)]
		result = build(reviews=reviews)["review"]
		self.assertEqual(len(result), 5)
		self.assertEqual(result[0]["author"], {"@type": "Person", "name": "Buyer 0"})
		self.assertEqual(result[0]["reviewRating"], {"@type": "Rating", "ratingValue": 5, "bestRating": 5})
		self.assertEqual((result[0]["reviewBody"], result[0]["datePublished"]), ("Nice", "2026-11-01"))

	def test_a_reviewer_without_a_name_is_not_published_by_email(self):
		result = build(reviews=[self.review("buyer@example.com"), self.review(None), self.review("  ")])
		self.assertNotIn("review", result)

	def test_the_plain_text_comment_is_kept_as_written_and_trimmed(self):
		review = self.review(" Sara ", review_title="  ", comment="  S < M, L > XL ")
		(result,) = build(reviews=[review])["review"]
		self.assertEqual((result["author"]["name"], result["reviewBody"]), ("Sara", "S < M, L > XL"))
		self.assertNotIn("name", result)

	def test_a_rating_outside_one_to_five_is_skipped(self):
		result = build(reviews=[self.review("Sara", rating=0), self.review("Omar", rating=6)])
		self.assertNotIn("review", result)

	def test_a_review_without_a_date_has_no_date_published(self):
		(result,) = build(reviews=[{**self.review("Sara"), "creation": None}])["review"]
		self.assertNotIn("datePublished", result)


class TestOrganizationJsonLd(IntegrationTestCase):
	def test_the_organization_carries_its_contact_and_return_policy(self):
		set_store_settings(self, return_period=30, contact_phone="+966 11 555 0100", contact_email="  ")
		organization = seo.org_website_json_ld()[0]
		self.assertEqual(organization["@id"], product_schema.get_organization_id())
		self.assertEqual(
			organization["contactPoint"],
			{"@type": "ContactPoint", "contactType": "customer service", "telephone": "+966 11 555 0100"},
		)
		self.assertEqual(organization["hasMerchantReturnPolicy"]["merchantReturnDays"], 30)


class TestLegacyProductPageVariants(IntegrationTestCase):
	def test_sizes_take_the_shape_the_json_ld_reads(self):
		sizes = [
			{"item_code": "A", "size": "S", "price": 10, "stock_detail": {"in_stock": 1}},
			{"item_code": "B", "size": "M", "price": None, "stock_detail": {"in_stock": 1}},
		]
		self.assertEqual(
			product_schema.get_size_variants(sizes),
			[
				{"sku": "A", "size": "S", "title": "S", "price": 10, "available": True},
				{"sku": "B", "size": "M", "title": "M", "price": None, "available": False},
			],
		)

	def test_with_nothing_in_stock_a_priced_size_is_selected(self):
		sizes = [
			{"size": "S", "price": None, "stock_detail": {"in_stock": 0}},
			{"size": "L", "price": 12, "stock_detail": {"in_stock": 0}},
		]
		self.assertEqual(get_selected_item(sizes, None)["size"], "L")
		self.assertEqual(get_selected_item(sizes, "S")["size"], "S")


class TwoSizeProductMixin:
	"""A published product whose sizes S and L are two Items, priced 10 and 15."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		suffix = frappe.generate_hash(length=8)
		cls.route = f"schema-test-{suffix}"
		cls.small, cls.large = (make_item(f"ZZ Schema {label} {suffix}") for label in ("S", "L"))
		variant = frappe.new_doc("Style Attribute Variant")
		variant.update(
			{
				"configurator": get_test_configurator(),
				"item_style": get_test_item(),
				"attribute_value": f"Val {suffix}",
				"display_name": "Schema Mug",
				"route": cls.route,
			}
		)
		variant.append("images", {"image": "/assets/seo-test.jpg"})
		variant.append("sizes", {"size": "S", "item_code": cls.small})
		variant.append("sizes", {"size": "L", "item_code": cls.large})
		variant.is_published = 1
		cls.variant = variant.insert(ignore_permissions=True).name
		price_list = frappe.get_cached_doc("Commera Settings").sale_price_list
		for item_code, rate in ((cls.small, 10), (cls.large, 15)):
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item_code,
					"price_list": price_list,
					"price_list_rate": rate,
				}
			).insert(ignore_permissions=True)

	def set_json_ld_override(self, json_ld: str | None):
		frappe.db.set_value("Style Attribute Variant", self.variant, "json_ld", json_ld)
		frappe.clear_document_cache("Style Attribute Variant", self.variant)


class TestStandardProductPageSize(TwoSizeProductMixin, IntegrationTestCase):
	def test_the_size_param_selects_that_size(self):
		from commera.sdk import catalog

		self.assertEqual(catalog.get_product(self.route, "L")["selected_variant_id"], self.large)
		self.assertEqual(catalog.get_product(self.route, "S")["selected_variant_id"], self.small)
		self.assertIsNotNone(catalog.get_product(self.route, "No Such Size"))

	def test_the_meta_price_is_the_selected_size_s(self):
		from commera.sdk import catalog
		from commera.themes.commera_standard.pages.products import details

		for size_name, price in (("L", "15.00"), ("S", "10.00")):
			with self.subTest(size_name):
				context = frappe._dict(breadcrumb_links=[])
				details.add_seo(context, catalog.get_product(self.route, size_name))
				self.assertEqual(context.seo["price"], price)
				self.assertEqual(context.json_ld[0]["@type"], "ProductGroup")

	def test_the_merchant_s_own_json_ld_wins(self):
		from commera.sdk import catalog
		from commera.themes.commera_standard.pages.products import details

		self.set_json_ld_override('{"@type": "Custom"}')
		self.addCleanup(self.set_json_ld_override, None)
		context = frappe._dict(breadcrumb_links=[])
		details.add_seo(context, catalog.get_product(self.route))
		self.assertEqual(context.json_ld[0], {"@type": "Custom"})


class TestProductJsonLdPreview(TwoSizeProductMixin, IntegrationTestCase):
	def test_the_preview_describes_the_sizes_as_the_storefront_does(self):
		schema = frappe.parse_json(seo.generate_product_json_ld(self.variant))
		self.assertEqual(schema["@type"], "ProductGroup")
		self.assertEqual([variant["sku"] for variant in schema["hasVariant"]], [self.small, self.large])
		currency = get_product_detail(self.route)["currency"]
		self.assertEqual({variant["offers"]["priceCurrency"] for variant in schema["hasVariant"]}, {currency})

	def test_the_preview_leaves_the_cached_record_alone(self):
		self.set_json_ld_override('{"@type": "Custom"}')
		self.addCleanup(self.set_json_ld_override, None)
		seo.generate_product_json_ld(self.variant)
		self.assertEqual(
			frappe.get_cached_doc("Style Attribute Variant", self.variant).json_ld, '{"@type": "Custom"}'
		)
