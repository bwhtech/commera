import frappe
from frappe.tests import IntegrationTestCase

from commera import product_schema, seo
from commera.localization.markets import get_store_country
from commera.tests.test_seo import SitemapFixtureMixin
from commera.www.products.details import get_schema_color, get_schema_variants

VALID_EAN_13 = "4006381333931"


def size(sku, price, available=True, title=None):
	return {"sku": sku, "size": title or sku, "title": title or sku, "price": price, "available": available}


def build(variants=None, reviews=None, price=10, **variant_fields):
	return seo.build_product_json_ld(
		{"display_name": "Mug", "route": "mug", **variant_fields},
		{"item_code": "MUG", "brand": "Acme"},
		images=["/files/mug.png"],
		price=price,
		availability="InStock",
		currency="SAR",
		variants=variants,
		reviews=reviews,
	)


def set_store_settings(test, **values):
	frappe.db.set_single_value("Commera Settings", values)
	frappe.clear_document_cache("Commera Settings", "Commera Settings")
	test.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")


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
		self.assertNotIn("offers", result)

	def test_a_size_the_market_does_not_price_is_left_out(self):
		result = build([size("MUG-S", 10), size("MUG-L", None)])
		self.assertEqual(result["@type"], "Product")
		self.assertEqual(result["sku"], "MUG-S")
		self.assertEqual(result["offers"]["price"], "10.00")

	def test_the_one_priced_size_sets_the_offer_even_when_another_size_is_selected(self):
		result = build([size("MUG-S", None), size("MUG-L", 15, available=False)], price=None)
		self.assertEqual(result["sku"], "MUG-L")
		self.assertEqual(result["offers"]["price"], "15.00")
		self.assertEqual(result["offers"]["availability"], "https://schema.org/OutOfStock")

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


class TestOffer(IntegrationTestCase):
	def test_an_offer_names_the_condition_and_the_seller(self):
		offer = build()["offers"]
		self.assertEqual(offer["itemCondition"], "https://schema.org/NewCondition")
		self.assertEqual(offer["seller"]["@id"], product_schema.get_organization_id())

	def test_the_return_window_becomes_a_return_policy(self):
		set_store_settings(self, return_period=14)
		policy = build()["offers"]["hasMerchantReturnPolicy"]
		self.assertEqual(policy["merchantReturnDays"], 14)
		self.assertEqual(policy["applicableCountry"], get_store_country().upper())
		self.assertEqual(
			policy["returnPolicyCategory"], "https://schema.org/MerchantReturnFiniteReturnWindow"
		)

	def test_no_return_window_states_no_policy(self):
		set_store_settings(self, return_period=0)
		self.assertNotIn("hasMerchantReturnPolicy", build()["offers"])


class TestReviewJsonLd(IntegrationTestCase):
	def review(self, reviewer, rating=5, **fields):
		return {"reviewer": reviewer, "rating": rating, "creation": "2026-11-01 10:00:00", **fields}

	def test_named_reviews_are_listed_newest_first_up_to_five(self):
		reviews = [
			self.review(f"Buyer {number}", review_title="Good", comment="<p>Nice</p>") for number in range(7)
		]
		result = build(reviews=reviews)["review"]
		self.assertEqual(len(result), 5)
		self.assertEqual(result[0]["author"], {"@type": "Person", "name": "Buyer 0"})
		self.assertEqual(result[0]["reviewRating"], {"@type": "Rating", "ratingValue": 5, "bestRating": 5})
		self.assertEqual((result[0]["reviewBody"], result[0]["datePublished"]), ("Nice", "2026-11-01"))

	def test_a_reviewer_without_a_name_is_not_published_by_email(self):
		result = build(reviews=[self.review("buyer@example.com"), self.review(None)])
		self.assertNotIn("review", result)


class TestOrganizationJsonLd(IntegrationTestCase):
	def test_the_organization_carries_its_contact_and_return_policy(self):
		set_store_settings(self, return_period=30, contact_phone="+966 11 555 0100", contact_email="")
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
			get_schema_variants(sizes),
			[
				{"sku": "A", "size": "S", "title": "S", "price": 10, "available": True},
				{"sku": "B", "size": "M", "title": "M", "price": None, "available": False},
			],
		)

	def test_the_placeholder_option_is_not_a_colour(self):
		self.assertIsNone(get_schema_color("Standard"))
		self.assertEqual(get_schema_color("Blue"), "Blue")


class TestStandardProductPageSize(SitemapFixtureMixin, IntegrationTestCase):
	def test_the_size_param_selects_that_size(self):
		from commera.sdk import catalog

		self.assertEqual(catalog.get_product(self.published_route, "M")["selected_variant_id"], self.item)
		self.assertIsNotNone(catalog.get_product(self.published_route, "No Such Size"))
