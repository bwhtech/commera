# Copyright (c) 2026, company@bwhstudios.com and Contributors
# The admin list screens' shared contract: sort_by, conditions, tab_counts and validation.

import frappe
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from frappe.utils.data import add_days, today

from commera.api.admin import discounts as admin_discounts
from commera.api.admin.b2b import get_quotes
from commera.api.admin.catalog import (
	add_products_to_collection,
	create_collection,
	create_product,
	get_pricing_rows,
	list_collections,
)
from commera.api.admin.inventory import book_stock_removal, get_inventory, get_stock_movements
from commera.api.admin.reviews import get_reviews
from commera.catalog.listing import get_product_chain
from commera.commera_ecommerce.doctype.product_review.product_review import get_review_name
from commera.tests.test_product_onboarding import ProductOnboardingTestCase


class AdminListTestCase(ProductOnboardingTestCase):
	"""Two products of two sizes each: Alpha in both collections, Beta in the first only."""

	def setUp(self):
		super().setUp()
		self.colour = self.make_colour_attribute()
		self.alpha = self.add_product("Alpha", price=100, stock=(20, 2))
		self.beta = self.add_product("Beta", price=300, sale_price=250, stock=(0, 10))
		book_stock_removal(self.item_codes(self.beta)[1], 2, self.warehouse)
		self.both = create_collection(f"Col {self.suffix} One")["name"]
		self.alpha_only = create_collection(f"Col {self.suffix} Two")["name"]
		add_products_to_collection([self.alpha, self.beta], self.both)
		add_products_to_collection([self.alpha], self.alpha_only)

	def make_colour_attribute(self):
		attribute = frappe.new_doc("Item Attribute")
		attribute.attribute_name = f"List Colour {self.suffix}"
		attribute.append("item_attribute_values", {"attribute_value": "Crimson", "abbr": "CRI"})
		attribute.insert()
		return attribute.name

	def add_product(self, name, price, sale_price=None, stock=()):
		item_template = create_product(
			title=f"Lists {self.suffix} {name}",
			category=self.item_group,
			options=[
				{"attribute": self.colour, "values": ["Crimson"]},
				{"attribute": "Size", "values": ["S", "M"]},
			],
			price=price,
			sale_price=sale_price,
		)["name"]
		for item_code, quantity in zip(self.item_codes(item_template), stock, strict=True):
			if quantity:
				make_stock_entry(item_code=item_code, qty=quantity, to_warehouse=self.warehouse, rate=10)
		return item_template

	def item_codes(self, item_template):
		return sorted(get_product_chain(item_template)["item_codes"])

	def assert_refused(self, call, **kwargs):
		with self.assertRaises(frappe.ValidationError):
			call(**kwargs)


class TestInventoryList(AdminListTestCase):
	def inventory(self, **kwargs):
		return get_inventory(search=f"Lists {self.suffix}", **kwargs)

	def stock(self, **kwargs):
		return [row["stock"] for row in self.inventory(**kwargs)["rows"]]

	def test_the_default_order_is_unchanged(self):
		self.assertEqual(self.stock(), [0, 2, 8, 20])

	def test_sort_by_runs_both_ways_across_pages(self):
		self.assertEqual(self.stock(sort_by="stock", sort_order="desc"), [20, 8, 2, 0])
		self.assertEqual(self.stock(sort_by="available", sort_order="asc"), [0, 2, 8, 20])
		pages = [
			self.stock(sort_by="stock", sort_order="desc", start=start, page_length=1) for start in range(4)
		]
		self.assertEqual(pages, [[20], [8], [2], [0]])
		self.assertEqual(self.inventory(page_length=1)["total"], 4)

	def test_availability_tabs_and_their_counts(self):
		self.assertEqual(self.stock(availability="in_stock"), [8, 20])
		self.assertEqual(self.stock(availability="low"), [2])
		self.assertEqual(self.inventory(availability="out")["tab_counts"], {"low": 1, "out": 1})

	def test_conditions_narrow_the_rows_and_the_counts(self):
		self.assertEqual(self.stock(conditions=[["availability", "in", ["low", "out"]]]), [0, 2])
		self.assertEqual(self.stock(conditions=[["availability", "!=", "in_stock"]]), [0, 2])
		self.assertEqual(self.stock(conditions=[["stock", "between", [1, 10]]]), [2, 8])
		narrowed = self.inventory(conditions='[["available", ">", 5]]')
		self.assertEqual(
			([row["stock"] for row in narrowed["rows"]], narrowed["tab_counts"]),
			([8, 20], {"low": 0, "out": 0}),
		)

	def test_collections_narrow_by_parameter_or_condition(self):
		alpha_codes = set(self.item_codes(self.alpha))
		self.assertEqual(
			{row["item_code"] for row in self.inventory(collection=self.alpha_only)["rows"]}, alpha_codes
		)
		outside = self.inventory(conditions=[["collection", "not in", [self.alpha_only]]])
		self.assertEqual({row["item_code"] for row in outside["rows"]}, set(self.item_codes(self.beta)))
		self.assertEqual(self.inventory(conditions=[["collection", "is", "not set"]])["rows"], [])

	def test_unknown_sorts_fields_and_values_are_refused(self):
		self.assert_refused(self.inventory, sort_by="owner")
		self.assert_refused(self.inventory, conditions=[["owner", "=", "x"]])
		self.assert_refused(self.inventory, conditions=[["availability", "=", "plenty"]])
		self.assert_refused(self.inventory, conditions=[["availability", "like", "%low%"]])


class TestStockMovementList(AdminListTestCase):
	def movements(self, **kwargs):
		return get_stock_movements(**{"search": f"Lists {self.suffix}", **kwargs})

	def deltas(self, **kwargs):
		return [row["delta"] for row in self.movements(**kwargs)["rows"]]

	def test_tabs_count_under_the_search(self):
		listed = self.movements()
		self.assertEqual(listed["total"], 4)
		self.assertEqual(listed["tab_counts"], {"received": 3, "sold": 0, "removed": 1, "stock_count": 0})
		self.assertEqual(self.deltas(tab="removed"), [-2])
		self.assertEqual(self.movements(tab="received")["total"], 3)

	def test_rows_link_to_their_product(self):
		products = {row["product_name"] for row in self.movements()["rows"]}
		self.assertEqual(products, {self.alpha, self.beta})
		by_sku = self.movements(search=self.item_codes(self.alpha)[0].lower())
		self.assertEqual([row["product_name"] for row in by_sku["rows"]], [self.alpha])

	def test_sort_and_conditions(self):
		self.assertEqual(self.deltas(sort_by="delta", sort_order="asc"), [-2, 2, 10, 20])
		self.assertEqual(sorted(self.deltas(conditions=[["delta", "<", 5]])), [-2, 2])
		self.assertEqual(len(self.deltas(conditions=[["delta", "is", "set"]])), 4)
		self.assertEqual(self.deltas(conditions=[["delta", "like", "%20%"]]), [20])
		self.assertEqual(sorted(self.deltas(conditions=[["delta", "not like", "%20%"]])), [-2, 2, 10])
		self.assertEqual(self.deltas(conditions=[["reason", "=", "Removed"]]), [-2])
		self.assertEqual(len(self.deltas(conditions=[["date", "=", today()]])), 4)
		self.assertEqual(len(self.deltas(conditions=[["date", "timespan", "today"]])), 4)
		self.assertEqual(self.deltas(conditions=[["date", "<", today()]]), [])

	def test_unknown_tabs_sorts_and_reasons_are_refused(self):
		self.assert_refused(self.movements, tab="lost")
		self.assert_refused(self.movements, sort_by="owner")
		self.assert_refused(self.movements, conditions=[["reason", "=", "Stolen"]])
		self.assert_refused(self.movements, conditions=[["voucher_no", "=", "x"]])


class TestPricingList(AdminListTestCase):
	def pricing(self, **kwargs):
		return get_pricing_rows(**{"search": f"Lists {self.suffix}", **kwargs})

	def products(self, **kwargs):
		return [row["product_name"] for row in self.pricing(**kwargs)["rows"]]

	def test_sorts_on_title_and_price_across_pages(self):
		self.assertEqual(self.products(sort_by="title", sort_order="asc"), [self.alpha, self.beta])
		self.assertEqual(self.products(sort_by="price", sort_order="desc"), [self.beta, self.alpha])
		self.assertEqual(
			self.products(sort_by="discounted_price", sort_order="desc"), [self.beta, self.alpha]
		)
		page = self.pricing(sort_by="price", sort_order="asc", start=1, page_length=1)
		self.assertEqual(([row["product_name"] for row in page["rows"]], page["total"]), ([self.beta], 2))

	def test_search_finds_a_sku_or_an_option(self):
		self.assertEqual(self.products(search=self.item_codes(self.beta)[0]), [self.beta])
		self.assertEqual(
			set(self.products(search="Crimson")) & {self.alpha, self.beta}, {self.alpha, self.beta}
		)

	def test_collection_conditions(self):
		self.assertEqual(self.products(conditions=[["collection", "=", self.alpha_only]]), [self.alpha])
		self.assertEqual(self.products(conditions=[["collection", "!=", self.alpha_only]]), [self.beta])
		self.assertEqual(self.products(collection=self.alpha_only), [self.alpha])

	def test_unknown_sorts_and_fields_are_refused(self):
		self.assert_refused(self.pricing, sort_by="stock")
		self.assert_refused(self.pricing, conditions=[["item_group", "=", "x"]])


class TestCollectionList(AdminListTestCase):
	def titles(self, **kwargs):
		listed = list_collections(search=f"Col {self.suffix}", **kwargs)["collections"]
		return [row["title"].rsplit(" ", 1)[1] for row in listed]

	def test_sorts_on_title_and_count_across_pages(self):
		self.assertEqual(self.titles(), ["One", "Two"])
		self.assertEqual(self.titles(sort_by="title", sort_order="desc"), ["Two", "One"])
		self.assertEqual(self.titles(sort_by="count", sort_order="asc"), ["Two", "One"])
		self.assertEqual(self.titles(sort_by="count", sort_order="desc", start=1, page_length=1), ["Two"])

	def test_an_unknown_sort_is_refused(self):
		self.assert_refused(list_collections, sort_by="created")


class TestDiscountList(AdminListTestCase):
	def setUp(self):
		super().setUp()
		self.small = self.save("a", times_used=1, discount_given=50)
		self.large = self.save("b", times_used=5, discount_given=10)
		self.later = self.save("c", starts_on=add_days(today(), 5))

	def save(self, letter, times_used=0, discount_given=0, **values):
		saved = admin_discounts.save_discount(
			{
				"method": "Code",
				"discount_type": "Amount Off Order",
				"value_type": "Percentage",
				"value": 10,
				"code": f"zz{self.suffix}{letter}",
				**values,
			}
		)
		frappe.db.set_value(
			"Commera Discount", saved["name"], {"times_used": times_used, "discount_given": discount_given}
		)
		return saved["name"]

	def names(self, **kwargs):
		return [
			row["name"] for row in admin_discounts.get_discounts(search=self.suffix, **kwargs)["discounts"]
		]

	def test_sorts_on_use_and_amount_given(self):
		self.assertEqual(self.names(sort_by="used", sort_order="desc"), [self.large, self.small, self.later])
		self.assertEqual(self.names(sort_by="given", sort_order="desc"), [self.small, self.large, self.later])
		self.assertEqual(self.names(sort_by="title", sort_order="asc"), [self.small, self.large, self.later])

	def test_conditions_narrow_the_rows_and_the_tab_counts(self):
		listed = admin_discounts.get_discounts(search=self.suffix)
		self.assertEqual(listed["tab_counts"], {"active": 2, "scheduled": 1})
		narrowed = admin_discounts.get_discounts(search=self.suffix, conditions=[["times_used", ">", 2]])
		self.assertEqual([row["name"] for row in narrowed["discounts"]], [self.large])
		self.assertEqual((narrowed["total"], narrowed["tab_counts"]), (1, {"active": 1, "scheduled": 0}))
		self.assertEqual(len(self.names(conditions=[["method", "=", "Code"]])), 3)

	def test_unknown_sorts_and_fields_are_refused(self):
		self.assert_refused(admin_discounts.get_discounts, sort_by="value")
		self.assert_refused(admin_discounts.get_discounts, conditions=[["value", ">", 1]])


class TestReviewList(AdminListTestCase):
	def setUp(self):
		super().setUp()
		self.add_review("a", rating=5, published=1)
		self.add_review("b", rating=2, verified=1)
		self.add_review("c", rating=4)

	def add_review(self, letter, rating, published=0, verified=0):
		review = frappe.new_doc("Product Review")
		review.variant = self.variant.name
		review.item_style = self.item_template
		review.owner = f"zz-{self.suffix.lower()}-{letter}@example.com"
		review.rating = rating
		review.review_title = f"Review {self.suffix} {letter}"
		review.is_published = published
		review.verified_purchase = verified
		# autoname reads the owner before insert stamps it, so the name is given up front.
		review.insert(set_name=get_review_name(review.variant, review.owner))

	def reviews(self, **kwargs):
		return get_reviews(search=self.suffix, **kwargs)

	def ratings(self, **kwargs):
		return [row["rating"] for row in self.reviews(**kwargs)["reviews"]]

	def test_tab_counts_and_rating_sort(self):
		listed = self.reviews()
		self.assertEqual((listed["total"], listed["tab_counts"]), (2, {"unpublished": 2, "published": 1}))
		self.assertEqual(self.ratings(sort_by="rating", sort_order="asc"), [2, 4])
		self.assertEqual(self.ratings(sort_by="rating", sort_order="desc", start=1, page_length=1), [2])

	def test_conditions_narrow_the_rows_and_the_tab_counts(self):
		narrowed = self.reviews(conditions=[["rating", ">=", 4]])
		self.assertEqual(narrowed["tab_counts"], {"unpublished": 1, "published": 1})
		self.assertEqual(self.ratings(conditions=[["verified_purchase", "=", 1]]), [2])
		self.assertEqual(len(self.ratings(conditions=[["creation", "=", today()]])), 2)
		self.assertEqual(self.ratings(conditions=[["creation", "<", today()]]), [])

	def test_unknown_sorts_and_fields_are_refused(self):
		self.assert_refused(self.reviews, sort_by="title")
		self.assert_refused(self.reviews, conditions=[["owner", "=", "x"]])


class TestQuoteList(AdminListTestCase):
	def setUp(self):
		super().setUp()
		self.requested = self.add_quote("Bravo", days_ago=3, total=500, qty=5)
		self.quoted = self.add_quote("Alpha", days_ago=1, total=100, qty=1, status="Quoted", valid_for=10)
		self.declined = self.add_quote("Charlie", days_ago=2, total=900, qty=2, status="Declined")

	def add_quote(self, buyer, days_ago, total, qty, status=None, valid_for=None):
		quote = frappe.get_doc(
			{
				"doctype": "Quotation",
				"name": f"ZZ-LISTQ-{frappe.generate_hash(length=8)}",
				"quotation_to": "Customer",
				"customer_name": f"ZZ {self.suffix} {buyer}",
				"transaction_date": add_days(today(), -days_ago),
				"valid_till": add_days(today(), valid_for) if valid_for else None,
				"currency": "INR",
				"grand_total": total,
				"commera_is_b2b_quote": 1,
				"commera_b2b_quote_status": status,
				"docstatus": 1 if status == "Quoted" else 0,
			}
		)
		quote.db_insert()
		item_code = self.item_codes(self.alpha)[0]
		line = frappe.get_doc(
			{
				"doctype": "Quotation Item",
				"name": frappe.generate_hash(length=10),
				"parent": quote.name,
				"parenttype": "Quotation",
				"parentfield": "items",
				"item_code": item_code,
				"item_name": item_code,
				"qty": qty,
			}
		)
		line.db_insert()
		return quote.name

	def names(self, **kwargs):
		return [row["name"] for row in get_quotes(search=f"ZZ {self.suffix}", **kwargs)["quotes"]]

	def test_the_default_order_keeps_tab_priority(self):
		self.assertEqual(self.names(), [self.requested, self.quoted, self.declined])

	def test_sorts_on_each_column(self):
		self.assertEqual(
			self.names(sort_by="total", sort_order="desc"), [self.declined, self.requested, self.quoted]
		)
		self.assertEqual(
			self.names(sort_by="buyer", sort_order="asc"), [self.quoted, self.requested, self.declined]
		)
		self.assertEqual(
			self.names(sort_by="units", sort_order="asc"), [self.quoted, self.declined, self.requested]
		)
		self.assertEqual(
			self.names(sort_by="date", sort_order="desc"), [self.quoted, self.declined, self.requested]
		)
		self.assertEqual(self.names(sort_by="valid_till", sort_order="asc")[0], self.quoted)

	def test_conditions_narrow_the_rows_and_the_tab_counts(self):
		listed = get_quotes(search=f"ZZ {self.suffix}", conditions=[["grand_total", ">", 200]])
		self.assertEqual([row["name"] for row in listed["quotes"]], [self.requested, self.declined])
		self.assertEqual(listed["tab_counts"], {"requested": 1, "quoted": 0, "accepted": 0, "closed": 1})
		self.assertEqual(self.names(conditions=[["status", "=", "Declined"]]), [self.declined])
		self.assertEqual(self.names(conditions=[["grand_total", "like", "%900%"]]), [self.declined])
		self.assertEqual(
			self.names(conditions=[["grand_total", "not like", "%900%"]]), [self.requested, self.quoted]
		)
		self.assertEqual(self.names(conditions=[["date", "=", add_days(today(), -1)]]), [self.quoted])
		between = [["date", "between", [add_days(today(), -3), add_days(today(), -2)]]]
		self.assertEqual(self.names(conditions=between), [self.requested, self.declined])

	def test_unknown_sorts_and_fields_are_refused(self):
		self.assert_refused(get_quotes, sort_by="po_no")
		self.assert_refused(get_quotes, conditions=[["po_no", "=", "x"]])
