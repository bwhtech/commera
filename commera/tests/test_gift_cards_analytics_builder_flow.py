# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Integration tests for gift card revenue exclusion, Insights workbook, Builder themes, and Flow AI skill.

from __future__ import annotations

import json
import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.data import add_days, cint, flt, today

from commera.analytics.queries import get_period_kpis, get_top_products
from commera.api.admin.analytics import get_revenue_report, read_window_totals
from commera.api.admin.analytics_dashboard import get_live_view, get_sales_timeseries
from commera.api.admin.orders import get_overview as get_admin_overview
from commera.builder_themes.agent_context import get_agent_context
from commera.builder_themes.page_data import get_data_for
from commera.builder_themes.pages import (
	PRODUCT_DETAIL,
	PRODUCT_LISTING,
	get_theme_pages,
	is_builder_installed,
)
from commera.builder_themes.recipes import get_recipes
from commera.builder_themes.renderer import BuilderThemePageRenderer
from commera.builder_themes.theme import create_builder_theme
from commera.gift_cards import ledger
from commera.gift_cards.accounting import ensure_gift_card_accounting
from commera.gift_cards.fulfillment import fulfill_order_gift_cards
from commera.gift_cards.gl import post_gift_card_payment_entry
from commera.gift_cards.products import create_gift_card_product
from commera.gift_cards.refunds import revoke_purchased_gift_cards_for_refund
from commera.platform.compat import get_company_account, make_sales_invoice

debit_gift_card = ledger.debit
disable_gift_card = ledger.disable
issue_gift_card = ledger.issue
from commera.orders.invoicing import create_sales_invoice
from commera.platform.roles import COMMERA_ADMIN
from commera.platform.store_config import get_store_company, get_store_currency
from commera.sdk import STORE_ORDER_TYPE
from commera.tests.test_admin_customers import make_customer, make_item
from commera.tests.test_admin_orders import ensure_fiscal_year
from commera.tests.test_insights_workbook import get_filters, get_site_tables, read_workbook
from commera.tests.test_order_access import make_staff_user
from commera.tests.test_product_details import ProductDetailPriceTestCase


def make_webshop_sales_order(
	customer: str,
	items: list[dict],
	*,
	payment_mode: str = "Cash",
	submit: bool = True,
	transaction_date: str | None = None,
):
	company = get_store_company()
	currency = get_store_currency(company)
	order_date = transaction_date or today()
	order = frappe.get_doc(
		{
			"doctype": "Sales Order",
			"customer": customer,
			"company": company,
			"currency": currency,
			"order_type": STORE_ORDER_TYPE,
			"transaction_date": order_date,
			"delivery_date": order_date,
			"custom_ecommerce_payment_mode": payment_mode,
			"items": [
				{
					"item_code": row["item_code"],
					"qty": row.get("qty", 1),
					"rate": row["rate"],
					"delivery_date": order_date,
				}
				for row in items
			],
		}
	)
	order.insert(ignore_permissions=True)
	if submit:
		order.submit()
	return order


class TestGiftCardRevenueAnalytics(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_fiscal_year()
		cls.company = get_store_company()
		cls.currency = get_store_currency(cls.company)

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "Commera Settings", "Commera Settings")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		frappe.set_user("Administrator")
		accounts = ensure_gift_card_accounting(self.company)
		settings = frappe.get_doc("Commera Gift Card Settings")
		settings.enabled = 1
		settings.liability_account = accounts["liability_account"]
		settings.promotional_expense_account = accounts["promotional_expense_account"]
		settings.breakage_income_account = accounts["breakage_income_account"]
		settings.tax_exempt_item_tax_template = accounts["tax_exempt_item_tax_template"]
		settings.post_gl_on_manual_issue = 1
		settings.save(ignore_permissions=True)
		frappe.clear_document_cache("Commera Gift Card Settings", "Commera Gift Card Settings")

		self.admin_user = make_staff_user(COMMERA_ADMIN)
		self.customer = make_customer(currency=self.currency, name="GC Analytics Buyer")
		self.merch_item = make_item()
		product = create_gift_card_product(
			title=f"ZZ Analytics Gift Card {frappe.generate_hash(length=6)}",
			denominations=[100],
			publish=1,
		)
		self.gift_card_item = product["variants"][0]["item_code"]

	def test_revenue_report_excludes_gift_card_purchases_and_counts_redemptions(self):
		frappe.set_user(self.admin_user)
		baseline = get_revenue_report(days=7)
		baseline_window = read_window_totals(today(), today())
		baseline_overview = get_admin_overview()
		frappe.set_user("Administrator")
		baseline_kpis = get_period_kpis(today(), today())
		baseline_series = get_sales_timeseries(today(), today())
		baseline_live = get_live_view()

		# 1. Pure gift card purchase ($100) must not count in Gross or Net Sales.
		gc_only_order = make_webshop_sales_order(
			self.customer, [{"item_code": self.gift_card_item, "qty": 1, "rate": 100.0}]
		)
		create_sales_invoice(gc_only_order, "Cash", 100.0, f"GC-BUY-{gc_only_order.name}")
		issued_purchased = fulfill_order_gift_cards(gc_only_order.name)
		self.assertEqual(len(issued_purchased), 1)
		self.assertEqual(cint(gc_only_order.commera_digital_only), 1)

		# 2. Mixed order ($200 merchandise + $100 gift card) counts only $200 in sales.
		mixed_order = make_webshop_sales_order(
			self.customer,
			[
				{"item_code": self.merch_item, "qty": 1, "rate": 200.0},
				{"item_code": self.gift_card_item, "qty": 1, "rate": 100.0},
			],
		)
		create_sales_invoice(mixed_order, "Cash", 300.0, f"MIX-{mixed_order.name}")
		issued_mixed = fulfill_order_gift_cards(mixed_order.name)
		self.assertEqual(len(issued_mixed), 1)

		# 3. Merchandise order ($150) redeemed 100% by Gift Card counts at full $150 revenue.
		manual_card = issue_gift_card(initial_value=200.0, company=self.company, currency=self.currency)[
			"gift_card"
		]["name"]
		redeemed_order = make_webshop_sales_order(
			self.customer,
			[{"item_code": self.merch_item, "qty": 1, "rate": 150.0}],
			payment_mode="Gift Card",
		)
		redeemed_invoice = make_sales_invoice(redeemed_order.name, ignore_permissions=True)
		redeemed_invoice.flags.ignore_permissions = True
		redeemed_invoice.insert()
		redeemed_invoice.submit()
		gc_payment = post_gift_card_payment_entry(
			redeemed_invoice, 150.0, payment_type="Receive", reference_no=f"GC-RED-{redeemed_order.name}"
		)
		debit_gift_card(
			manual_card,
			150.0,
			transaction_type="Redeem",
			reference_doctype="Sales Order",
			reference_name=redeemed_order.name,
			payment_entry=gc_payment.name,
			post_gl=0,
		)

		# 4. Recognize breakage ($40) on a separate manually issued card.
		breakage_card = issue_gift_card(initial_value=40.0, company=self.company, currency=self.currency)[
			"gift_card"
		]["name"]
		disable_gift_card(breakage_card, reason="Expired breakage", recognize_breakage=1)

		frappe.set_user(self.admin_user)
		report = get_revenue_report(days=7)
		window = read_window_totals(today(), today())
		overview = get_admin_overview()
		frappe.set_user("Administrator")
		kpis = get_period_kpis(today(), today())
		series = get_sales_timeseries(today(), today())
		live = get_live_view()
		top_products = get_top_products(today(), today(), sort_by="revenue", limit=50)

		expected_merchandise_delta = 350.0
		expected_order_delta = 2

		# Revenue report Gross/Net Sales exclude the $200 of gift card items across orders 1 and 2.
		self.assertAlmostEqual(
			flt(report["stats"]["revenue"]["value"]) - flt(baseline["stats"]["revenue"]["value"]),
			expected_merchandise_delta,
			places=2,
		)
		self.assertIn("net_sales", report["stats"])
		self.assertAlmostEqual(
			flt(report["stats"]["net_sales"]["value"]) - flt(baseline["stats"]["net_sales"]["value"]),
			expected_merchandise_delta,
			places=2,
		)
		self.assertEqual(
			report["stats"]["orders"]["value"] - baseline["stats"]["orders"]["value"],
			expected_order_delta,
		)

		# Dedicated gift card liability and activity summary block.
		self.assertIn("gift_cards", report)
		gc_summary = report["gift_cards"]
		gc_base = baseline["gift_cards"]
		self.assertAlmostEqual(flt(gc_summary["sold"]) - flt(gc_base["sold"]), 200.0, places=2)
		self.assertAlmostEqual(
			flt(gc_summary["manually_issued"]) - flt(gc_base["manually_issued"]), 240.0, places=2
		)
		self.assertAlmostEqual(flt(gc_summary["redeemed"]) - flt(gc_base["redeemed"]), 150.0, places=2)
		self.assertAlmostEqual(
			flt(gc_summary["recognized_breakage"]) - flt(gc_base["recognized_breakage"]), 40.0, places=2
		)
		# Outstanding: +100 (gc_only) +100 (mixed) +50 (manual remainder) +0 (breakage) = +250.
		self.assertAlmostEqual(
			flt(gc_summary["outstanding_liability"]) - flt(gc_base["outstanding_liability"]),
			250.0,
			places=2,
		)

		# Sibling analytics KPI helpers stay consistent with get_revenue_report.
		self.assertAlmostEqual(
			flt(window["revenue"]) - flt(baseline_window["revenue"]),
			expected_merchandise_delta,
			places=2,
		)
		self.assertEqual(window["orders"] - baseline_window["orders"], expected_order_delta)
		self.assertAlmostEqual(
			flt(kpis["total_sales"]) - flt(baseline_kpis["total_sales"]),
			expected_merchandise_delta,
			places=2,
		)
		self.assertEqual(kpis["orders"] - baseline_kpis["orders"], expected_order_delta)
		self.assertAlmostEqual(
			flt(series["sales"][-1]) - flt(baseline_series["sales"][-1]),
			expected_merchandise_delta,
			places=2,
		)
		self.assertAlmostEqual(
			flt(live["today"]["sales"]) - flt(baseline_live["today"]["sales"]),
			expected_merchandise_delta,
			places=2,
		)
		overview_revenue = next(row for row in overview["stats"] if row["key"] == "revenue")["value"]
		baseline_overview_revenue = next(
			row for row in baseline_overview["stats"] if row["key"] == "revenue"
		)["value"]
		self.assertAlmostEqual(
			flt(overview_revenue) - flt(baseline_overview_revenue),
			expected_merchandise_delta,
			places=2,
		)
		self.assertNotIn(self.gift_card_item, [row["item_code"] for row in top_products])
		self.assertIn(self.merch_item, [row["item_code"] for row in top_products])

	def test_refunding_unused_purchased_gift_card_does_not_reduce_net_sales(self):
		frappe.set_user(self.admin_user)
		baseline = get_revenue_report(days=7)
		frappe.set_user("Administrator")

		gc_order = make_webshop_sales_order(
			self.customer, [{"item_code": self.gift_card_item, "qty": 1, "rate": 100.0}]
		)
		invoice = create_sales_invoice(gc_order, "Cash", 100.0, f"GC-REF-{gc_order.name}")
		issued = fulfill_order_gift_cards(gc_order.name)
		cards = [frappe.get_doc("Commera Gift Card", issued[0])]
		revoke_purchased_gift_cards_for_refund(gc_order.name, cards, reverse_invoice_gl=True)

		# Post the cash refund Payment Entry against the invoice.
		cash_account = get_company_account(self.company, "default_cash_account")
		refund_pe = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Pay",
				"mode_of_payment": "Cash",
				"company": self.company,
				"party_type": "Customer",
				"party": self.customer,
				"paid_from": cash_account,
				"paid_to": invoice.debit_to,
				"paid_amount": 100.0,
				"received_amount": 100.0,
				"reference_no": f"GC-REF-{gc_order.name}",
				"reference_date": today(),
			}
		).insert(ignore_permissions=True)
		refund_pe.submit()

		frappe.set_user(self.admin_user)
		report = get_revenue_report(days=7)
		self.assertAlmostEqual(
			flt(report["stats"]["revenue"]["value"]) - flt(baseline["stats"]["revenue"]["value"]),
			0.0,
			places=2,
		)
		self.assertAlmostEqual(
			flt(report["stats"]["refunds"]["value"]) - flt(baseline["stats"]["refunds"]["value"]),
			0.0,
			places=2,
		)
		self.assertAlmostEqual(
			flt(report["stats"]["net_sales"]["value"]) - flt(baseline["stats"]["net_sales"]["value"]),
			0.0,
			places=2,
		)

	def test_a_currency_without_an_exchange_rate_stays_out_of_store_currency_totals(self):
		from commera.analytics.queries import get_gift_card_window_summary
		from commera.gift_cards.breakage import preview_breakage
		from commera.gift_cards.gl import convert_amount_for_reporting, summarize_reporting_amounts
		from commera.gift_cards.queries import get_liability_summary

		foreign = "KWD" if self.currency != "KWD" else "BHD"
		for field in ("from_currency", "to_currency"):
			frappe.db.delete("Currency Exchange", {field: foreign})

		def read_window():
			return get_gift_card_window_summary(add_days(today(), -1), add_days(today(), 1))

		summary_before, window_before = get_liability_summary(), read_window()
		held_before = summary_before["unconverted_totals"].get(foreign, 0)
		issued = [issue_gift_card(500.125, currency=foreign, post_gl=0), issue_gift_card(40, post_gl=0)]
		summary, window = get_liability_summary(), read_window()

		for before, after in ((summary_before, summary), (window_before, window)):
			self.assertAlmostEqual(after["outstanding_liability"] - before["outstanding_liability"], 40, 2)
			self.assertIn(foreign, after["unconverted_currencies"])
			self.assertAlmostEqual(after["unconverted_totals"][foreign] - held_before, 500.125, 3)
		self.assertAlmostEqual(window["manually_issued"] - window_before["manually_issued"], 40, 2)

		self.assertIsNone(convert_amount_for_reporting(500, foreign, self.currency))
		self.assertEqual(convert_amount_for_reporting(500.129, "USD", "USD"), 500.13)
		self.assertEqual(
			summarize_reporting_amounts(
				[(foreign, 1.125), {"currency": foreign, "amount": 2}, (self.currency, 5)], self.currency
			),
			{
				"currency": self.currency,
				"amount": 5,
				"unconverted_currencies": [foreign],
				"unconverted_totals": {foreign: 3.125},
			},
		)

		names = [row["gift_card"]["name"] for row in issued]
		frappe.db.set_value(
			"Commera Gift Card",
			{"name": ("in", names)},
			{"status": "Expired", "expires_on": add_days(today(), -1)},
		)
		preview = preview_breakage(gift_cards=names)
		self.assertEqual((preview["currency"], preview["total_breakage"]), (self.currency, 40))
		self.assertEqual(preview["unconverted_totals"], {foreign: 500.125})


class TestGiftCardInsightsWorkbook(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_fiscal_year()
		cls.company = get_store_company()
		cls.currency = get_store_currency(cls.company)

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		self.admin_user = make_staff_user(COMMERA_ADMIN)

	def test_sales_queries_exclude_gift_card_items_and_digital_only_orders(self):
		workbook = read_workbook()
		queries = workbook["queries"]

		order_items_filters = json.dumps(list(get_filters(queries["commera-order-items"])))
		self.assertIn("commera_is_gift_card", order_items_filters)

		self.assertIn("commera-order-gift-cards", queries)
		gc_item_filters = list(get_filters(queries["commera-order-gift-cards"]))
		self.assertTrue(
			any(
				rule["column"]["column_name"] == "commera_is_gift_card" and rule["value"] == 1
				for rule in gc_item_filters
			)
		)
		self.assertTrue(
			any(
				rule["column"]["column_name"] == "parenttype" and rule["value"] == "Sales Order"
				for rule in gc_item_filters
			)
		)

		orders_ops = json.dumps(queries["commera-orders"]["operations"])
		self.assertIn("commera-order-gift-cards", orders_ops)
		self.assertIn("commera_digital_only", orders_ops)
		self.assertIn("gift_card_amount", orders_ops)

		not_shipped_ops = json.dumps(queries["commera-not-shipped"]["operations"])
		self.assertIn("commera_digital_only", not_shipped_ops)

	def test_gift_card_queries_and_charts_cover_all_five_metrics_on_sales_dashboard(self):
		workbook = read_workbook()
		queries = workbook["queries"]
		charts = workbook["charts"]
		sales_dashboard = workbook["dashboards"]["commera-sales"]

		self.assertIn("commera-gift-cards", queries)
		self.assertIn("commera-gift-card-transactions", queries)
		self.assertIn("commera-gift-card-activity-numbers", charts)
		self.assertIn("commera-gift-card-liability-numbers", charts)

		activity_chart = charts["commera-gift-card-activity-numbers"]
		self.assertEqual(activity_chart["query"], "commera-gift-card-transactions")
		activity_ids = {col["id"] for col in activity_chart["config"]["number_columns"]}
		self.assertTrue(
			{
				"Gift Cards Sold",
				"Manually Issued",
				"Gift Cards Redeemed",
				"Recognized Breakage",
			}.issubset(activity_ids)
		)

		liability_chart = charts["commera-gift-card-liability-numbers"]
		self.assertEqual(liability_chart["query"], "commera-gift-cards")
		liability_ids = {col["id"] for col in liability_chart["config"]["number_columns"]}
		self.assertIn("Outstanding Liability", liability_ids)

		dashboard_charts = {item["chart"] for item in sales_dashboard["items"] if item.get("type") == "chart"}
		self.assertIn("commera-gift-card-activity-numbers", dashboard_charts)
		self.assertIn("commera-gift-card-liability-numbers", dashboard_charts)

		period_filter = next(item for item in sales_dashboard["items"] if item.get("filter_name") == "Period")
		self.assertEqual(
			period_filter["links"].get("commera-gift-card-activity-numbers"),
			"`commera-gift-card-transactions`.`transaction_date`",
		)

	def test_commera_admin_reads_gift_card_insights_tables_and_columns(self):
		workbook = read_workbook()
		ensure_gift_card_accounting(self.company)
		issued = issue_gift_card(
			initial_value=75.0,
			company=self.company,
			currency=self.currency,
			post_gl=0,
		)["gift_card"]["name"]

		for qname in ("commera-order-gift-cards", "commera-gift-cards", "commera-gift-card-transactions"):
			query = workbook["queries"][qname]
			parents = [
				rule["value"] for rule in get_filters(query) if rule["column"]["column_name"] == "parenttype"
			]
			for doctype, columns in get_site_tables(query):
				parent = parents[0] if frappe.get_meta(doctype).istable else None
				self.assertTrue(
					frappe.has_permission(doctype, "read", user=self.admin_user, parent_doctype=parent),
					f"Commera Admin cannot read {doctype}",
				)
				for column in columns:
					self.assertTrue(frappe.get_meta(doctype).has_field(column), f"{doctype}.{column}")

		frappe.set_user(self.admin_user)
		card_rows = frappe.get_list(
			"Commera Gift Card",
			filters={"name": issued},
			fields=["name", "status", "source", "company", "currency", "initial_value", "balance"],
		)
		self.assertEqual(len(card_rows), 1)
		self.assertEqual(flt(card_rows[0]["balance"]), 75.0)
		tx_rows = frappe.get_list(
			"Commera Gift Card Transaction",
			filters={"gift_card": issued},
			fields=["name", "gift_card", "transaction_type", "amount", "balance_after", "processed_at"],
		)
		self.assertEqual(len(tx_rows), 1)
		self.assertEqual(tx_rows[0]["transaction_type"], "Issue")
		self.assertEqual(flt(tx_rows[0]["amount"]), 75.0)


@unittest.skipUnless(is_builder_installed(), "Frappe Builder is not installed on this site")
class TestGiftCardBuilderThemes(ProductDetailPriceTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.form_dict.clear)
		ensure_fiscal_year()
		ensure_gift_card_accounting(get_store_company())
		self.regular_handle = self.make_priced_variant("REGULARBUILDER", default_rate=120)
		self.gc_product = create_gift_card_product(
			title=f"ZZ Builder Gift Card {frappe.generate_hash(length=6)}",
			denominations=[25, 50, 100],
			publish=1,
		)
		self.gc_handle = self.gc_product["handle"]
		self.theme_name = "Gift Card Builder Theme"
		create_builder_theme(self.theme_name)
		self.pages = get_theme_pages(self.theme_name)

	def test_product_page_data_and_cards_expose_is_gift_card(self):
		gc_data = get_data_for(PRODUCT_DETAIL, {"route": self.gc_handle})["product"]
		self.assertIs(gc_data["is_gift_card"], True)
		self.assertTrue(gc_data["has_sizes"])
		self.assertEqual(len(gc_data["sizes"]), 3)

		regular_data = get_data_for(PRODUCT_DETAIL, {"route": self.regular_handle})["product"]
		self.assertIs(regular_data["is_gift_card"], False)

		listing_cards = get_data_for(PRODUCT_LISTING, {})["products"]
		by_url = {card["url"]: card for card in listing_cards}
		self.assertIs(by_url[gc_data["url"]]["is_gift_card"], True)
		self.assertTrue(by_url[gc_data["url"]]["price"].startswith("From "))
		self.assertFalse(by_url[regular_data["url"]]["price"].startswith("From "))
		self.assertIs(by_url[regular_data["url"]]["is_gift_card"], False)

	def test_agent_context_documents_gift_cards_and_theme_slug_tokens(self):
		context = get_agent_context(self.pages[PRODUCT_DETAIL])
		self.assertIn("is_gift_card", context)
		for attr in (
			"data-commera-gift-recipient-send-to-recipient",
			"data-commera-gift-recipient-recipient-email",
			"data-commera-gift-recipient-recipient-name",
			"data-commera-gift-recipient-recipient-message",
			"data-commera-gift-recipient-send-on",
		):
			self.assertIn(attr, context)
		self.assertIn("gift-card-builder-theme-gift-card-", context)

	def test_buy_box_recipe_renders_recipient_form_for_gift_cards_only(self):
		sections = [recipe.get_block() for recipe in get_recipes(PRODUCT_DETAIL) if recipe.is_section]
		page = frappe.get_doc("Builder Page", self.pages[PRODUCT_DETAIL])
		page.blocks = frappe.as_json([{"element": "div", "blockId": "root", "children": sections}])
		page.published = 1
		page.save()

		settings = frappe.get_doc("Shop Theme Settings")
		settings.active_theme = self.theme_name
		settings.save()

		gc_renderer = BuilderThemePageRenderer(f"en/products/{self.gc_handle}")
		self.assertTrue(gc_renderer.can_render())
		gc_html = gc_renderer.render().get_data(as_text=True)
		for attr in (
			"data-commera-gift-recipient-send-to-recipient",
			"data-commera-gift-recipient-recipient-email",
			"data-commera-gift-recipient-recipient-name",
			"data-commera-gift-recipient-recipient-message",
			"data-commera-gift-recipient-send-on",
		):
			self.assertIn(attr, gc_html)

		regular_renderer = BuilderThemePageRenderer(f"en/products/{self.regular_handle}")
		self.assertTrue(regular_renderer.can_render())
		regular_html = regular_renderer.render().get_data(as_text=True)
		self.assertNotIn("data-commera-gift-recipient-send-to-recipient", regular_html)
