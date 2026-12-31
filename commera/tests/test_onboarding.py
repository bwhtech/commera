from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.tests import IntegrationTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from commera.api.admin import onboarding as onboarding_api
from commera.commera.doctype.shop_web_page.default_pages import DEFAULT_PAGES, add_default_pages
from commera.commera.doctype.shop_web_page.shop_web_page import DOCTYPE
from commera.platform.compat import get_company_account
from commera.platform.roles import COMMERA_ADMIN
from commera.setup import onboarding
from commera.setup.onboarding import set_default_app
from commera.setup.testing import SALE_PRICE_LIST, TEST_ABBR, TEST_COMPANY
from commera.taxes.regional import india
from commera.tests.test_discount_codes import run_in_another_request
from commera.tests.test_taxes import make_gstin
from commera.www.commera import get_boot

SETTINGS = "Commera Settings"
STORE = {
	"store_name": "Zz Onboarding Store",
	"store_category": "Home",
	"country": "India",
	"currency": "INR",
	"time_zone": "Asia/Kolkata",
}
GST_ADDRESS = {
	"address_line1": "7 Residency Road",
	"city": "Bengaluru",
	"state": "Karnataka",
	"pincode": "560025",
}
OTHER_COMPANY = "Zz Onboarding Other Company"
FOREIGN_PRICE_LIST = "Zz Onboarding USD Selling"


OTHER_WAREHOUSE = "Zz Onboarding Stores - ZZOOC"
BARE_COMPANY = "Zz Onboarding Bare Company"
BARE_CURRENCY = "ISK"
FIXTURE_SAVEPOINT = "existing_store_fixtures"
TEST_SAVEPOINT = "existing_store_test"


def remove_policy_pages():
	titles = [title for title, _body in DEFAULT_PAGES.values()]
	for name in frappe.get_all(
		DOCTYPE, or_filters={"route": ["in", list(DEFAULT_PAGES)], "name": ["in", titles]}, pluck="name"
	):
		frappe.delete_doc(DOCTYPE, name, force=True)


def make_other_company():
	frappe.get_doc(
		{
			"doctype": "Company",
			"name": OTHER_COMPANY,
			"company_name": OTHER_COMPANY,
			"abbr": "ZZOOC",
			"default_currency": "USD",
			"country": "United States",
			"chart_of_accounts": "Standard",
		}
	).db_insert()
	frappe.get_doc(
		{
			"doctype": "Warehouse",
			"name": OTHER_WAREHOUSE,
			"warehouse_name": "Zz Onboarding Stores",
			"company": OTHER_COMPANY,
			"is_group": 0,
		}
	).db_insert()
	frappe.get_doc(
		{"doctype": "Price List", "price_list_name": FOREIGN_PRICE_LIST, "selling": 1, "currency": "USD"}
	).insert(ignore_permissions=True)
	frappe.get_doc(
		{
			"doctype": "Company",
			"name": BARE_COMPANY,
			"company_name": BARE_COMPANY,
			"abbr": "ZZOBC",
			"default_currency": BARE_CURRENCY,
			"country": "Iceland",
			"chart_of_accounts": "Standard",
		}
	).db_insert()


class OnboardingSetupArgsTestCase(IntegrationTestCase):
	def test_fiscal_year_contains_today(self):
		self.assertEqual(onboarding.get_fiscal_year_dates(4, "2026-11-02"), ("2026-04-01", "2027-03-31"))
		self.assertEqual(onboarding.get_fiscal_year_dates(4, "2026-02-10"), ("2025-04-01", "2026-03-31"))
		self.assertEqual(onboarding.get_fiscal_year_dates(1, "2026-11-02"), ("2026-01-01", "2026-12-31"))
		self.assertEqual(onboarding.get_fiscal_year_dates(3, "2027-03-01"), ("2027-03-01", "2028-02-29"))

	def test_fiscal_year_start_month_follows_country(self):
		self.assertEqual(onboarding.get_fiscal_year_start_month("India"), 4)
		self.assertEqual(onboarding.get_fiscal_year_start_month("Australia"), 7)
		self.assertEqual(onboarding.get_fiscal_year_start_month("Germany"), 1)
		self.assertEqual(onboarding.get_fiscal_year_start_month(None), 1)

	def test_abbr_skips_one_a_company_holds(self):
		self.assertEqual(onboarding.get_company_abbr("Acme goods store"), "AGS")
		self.assertEqual(frappe.db.get_value("Company", TEST_COMPANY, "abbr"), TEST_ABBR)
		self.assertEqual(onboarding.get_company_abbr("Lovely Silk Dresses"), f"{TEST_ABBR}2")

	def test_args_carry_store_but_not_session_user_credentials(self):
		args = onboarding.build_setup_args("Zz Shop", "India", "INR", "Asia/Kolkata")

		self.assertEqual(args["company_name"], "Zz Shop")
		self.assertEqual(args["company_abbr"], "ZS")
		self.assertEqual(args["chart_of_accounts"], "Standard")
		self.assertEqual(args["timezone"], "Asia/Kolkata")
		self.assertTrue(args["fy_start_date"].endswith("-04-01"))
		self.assertTrue(args["fy_end_date"].endswith("-03-31"))
		for key in ("email", "password", "full_name"):
			self.assertNotIn(key, args)

	def test_args_keep_the_site_telemetry_choice(self):
		read_setting = frappe.get_system_settings
		for value in (0, 1):

			def telemetry_is(key, value=value):
				return value if key == "enable_telemetry" else read_setting(key)

			with self.subTest(value=value), patch("frappe.get_system_settings", side_effect=telemetry_is):
				args = onboarding.build_setup_args("Zz Shop", "India", "INR", "Asia/Kolkata")
				self.assertEqual(args["enable_telemetry"], value)

	def test_args_take_the_owner_telemetry_choice_over_the_site(self):
		read_setting = frappe.get_system_settings
		for choice in (0, 1):

			def telemetry_is_opposite(key, choice=choice):
				return 1 - choice if key == "enable_telemetry" else read_setting(key)

			with (
				self.subTest(choice=choice),
				patch("frappe.get_system_settings", side_effect=telemetry_is_opposite),
			):
				args = onboarding.build_setup_args(
					"Zz Shop", "India", "INR", "Asia/Kolkata", enable_telemetry=str(choice)
				)
				self.assertEqual(args["enable_telemetry"], choice)

	def test_args_take_explicit_month_and_abbr(self):
		args = onboarding.build_setup_args(
			"Zz Shop", "India", "INR", "Asia/Kolkata", "Standard with Numbers", 1, "ZZQ"
		)

		self.assertEqual(args["company_abbr"], "ZZQ")
		self.assertEqual(args["chart_of_accounts"], "Standard with Numbers")
		self.assertTrue(args["fy_start_date"].endswith("-01-01"))


class StartStoreSetupTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		onboarding.set_setup_status("")

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_setup_already_complete_is_done_without_a_job(self):
		companies = frappe.db.count("Company")
		with patch("frappe.enqueue") as enqueue:
			result = onboarding_api.start_store_setup(**STORE)

		self.assertEqual(result, {"status": "done", "error": None})
		enqueue.assert_not_called()
		self.assertEqual(frappe.db.count("Company"), companies)
		self.assertEqual(frappe.db.get_single_value(SETTINGS, "store_name"), STORE["store_name"])
		self.assertEqual(frappe.db.get_single_value(SETTINGS, "store_category"), STORE["store_category"])

	def test_the_category_is_optional_and_an_empty_one_is_saved_empty(self):
		onboarding_api.start_store_setup(**STORE)
		without_category = {key: value for key, value in STORE.items() if key != "store_category"}
		self.assertEqual(onboarding_api.start_store_setup(**without_category)["status"], "done")
		self.assertEqual(frappe.db.get_single_value(SETTINGS, "store_category"), "")

	def test_fresh_site_queues_the_job_once(self):
		with (
			patch("frappe.is_setup_complete", return_value=False),
			patch("commera.setup.onboarding.is_job_enqueued", return_value=True),
			patch("frappe.enqueue") as enqueue,
		):
			first = onboarding_api.start_store_setup(**STORE)
			second = onboarding_api.start_store_setup(**{**STORE, "store_name": "Zz Renamed"})

		self.assertEqual(first, {"status": "running", "error": None})
		self.assertEqual(second, {"status": "running", "error": None})
		enqueue.assert_called_once()
		self.assertEqual(enqueue.call_args.kwargs["job_id"], onboarding.SETUP_JOB_ID)
		self.assertEqual(enqueue.call_args.kwargs["setup_args"]["company_name"], STORE["store_name"])
		# The running job owns the settings, so the second call wrote nothing.
		self.assertEqual(frappe.db.get_single_value(SETTINGS, "store_name"), STORE["store_name"])

	def test_the_usage_data_choice_reaches_the_wizard(self):
		for choice in (0, 1):
			onboarding.set_setup_status("")
			with (
				self.subTest(choice=choice),
				patch("frappe.is_setup_complete", return_value=False),
				patch("frappe.enqueue") as enqueue,
			):
				onboarding_api.start_store_setup(**STORE, enable_telemetry=choice)
				self.assertEqual(enqueue.call_args.kwargs["setup_args"]["enable_telemetry"], choice)

	def test_a_gstin_reaches_the_job_only_with_its_address(self):
		if not india.is_installed():
			self.skipTest("India Compliance is not installed.")
		for address in (None, {**GST_ADDRESS, "city": ""}, {**GST_ADDRESS, "pincode": "411001"}):
			with (
				self.subTest(address=address),
				patch("frappe.is_setup_complete", return_value=False),
				patch("frappe.enqueue") as enqueue,
				self.assertRaises(frappe.ValidationError),
			):
				onboarding_api.start_store_setup(**STORE, gstin=make_gstin(), gst_address=address)
			enqueue.assert_not_called()

		with patch("frappe.is_setup_complete", return_value=False), patch("frappe.enqueue") as enqueue:
			onboarding_api.start_store_setup(
				**STORE, gstin=make_gstin().lower(), gst_address=frappe.as_json(GST_ADDRESS)
			)
		self.assertEqual(
			enqueue.call_args.kwargs["gst_registration"],
			{"gstin": make_gstin(), "gst_address": GST_ADDRESS},
		)

	def test_a_gstin_outside_india_or_without_india_compliance_is_refused(self):
		for country, installed in (("Germany", True), ("India", False)):
			with (
				self.subTest(country=country, installed=installed),
				patch("commera.taxes.regional.india.is_installed", return_value=installed),
				self.assertRaisesRegex(frappe.ValidationError, "only for stores in India"),
			):
				india.validate_new_registration(country, make_gstin(), GST_ADDRESS)

	def test_the_job_registers_the_new_company_for_gst(self):
		if not india.is_installed():
			self.skipTest("India Compliance is not installed.")
		company = frappe.db.get_value("Company", TEST_COMPANY, ["default_currency", "country"], as_dict=True)
		if company.country != "India":
			self.skipTest("The test company is not in India.")
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.db.rollback)
		frappe.db.set_value("Company", TEST_COMPANY, {"gstin": None, "gst_category": "Unregistered"})
		frappe.clear_document_cache("Company", TEST_COMPANY)
		with (
			patch("commera.setup.onboarding.run_frappe_setup"),
			patch("commera.setup.onboarding.create_payment_modes"),
			patch("frappe.publish_realtime"),
		):
			onboarding.run_store_setup(
				{"company_name": TEST_COMPANY, "currency": company.default_currency},
				{"gstin": make_gstin(), "gst_address": GST_ADDRESS},
			)

		self.assertEqual(frappe.db.get_value("Company", TEST_COMPANY, "gstin"), make_gstin())
		self.assertEqual(india.get_company_gst_address(TEST_COMPANY)["gstin"], make_gstin())
		self.assertEqual(frappe.db.get_single_value(SETTINGS, "store_setup_status"), "done")

	def test_a_new_store_starts_with_taxes_on_and_nil_rated_products(self):
		self.addCleanup(frappe.clear_document_cache, SETTINGS, SETTINGS)
		self.addCleanup(frappe.db.rollback)
		frappe.db.set_single_value(SETTINGS, {"taxes_enabled": 0, "default_item_tax_template": None})
		currency = frappe.db.get_value("Company", TEST_COMPANY, "default_currency")
		with (
			patch("commera.setup.onboarding.run_frappe_setup"),
			patch("commera.setup.onboarding.create_payment_modes"),
			patch("frappe.publish_realtime"),
		):
			onboarding.run_store_setup({"company_name": TEST_COMPANY, "currency": currency})

		self.assertEqual(frappe.db.get_single_value(SETTINGS, "store_setup_status"), "done")
		self.assertEqual(frappe.db.get_single_value(SETTINGS, "taxes_enabled"), 1)
		template = frappe.db.get_single_value(SETTINGS, "default_item_tax_template")
		if india.is_installed():
			self.assertEqual(
				frappe.db.get_value("Item Tax Template", template, ["company", "gst_treatment"]),
				(TEST_COMPANY, "Nil-Rated"),
			)
		else:
			self.assertFalse(template)

	def test_a_multi_line_gst_address_is_saved_on_one_line(self):
		fields = india.get_address_fields({**GST_ADDRESS, "address_line1": "Unit 4,\n7 Residency Road\n\n"})
		self.assertEqual(fields["address_line1"], "Unit 4, 7 Residency Road")

	def test_a_refused_gst_registration_does_not_fail_the_setup(self):
		self.addCleanup(frappe.db.rollback)
		currency = frappe.db.get_value("Company", TEST_COMPANY, "default_currency")
		with (
			patch("commera.setup.onboarding.run_frappe_setup"),
			patch("commera.setup.onboarding.create_payment_modes"),
			patch("commera.setup.onboarding.register_for_gst", side_effect=frappe.ValidationError("refused")),
			patch("frappe.publish_realtime"),
			patch("frappe.log_error") as log_error,
		):
			onboarding.run_store_setup({"company_name": TEST_COMPANY, "currency": currency}, {"gstin": "x"})

		log_error.assert_called_once_with(title="GST registration failed during store setup")
		self.assertEqual(frappe.db.get_single_value(SETTINGS, "store_setup_status"), "done")
		with patch("commera.taxes.regional.india.is_gst_registered", return_value=False):
			self.assertTrue(onboarding.is_gst_setup_failed(TEST_COMPANY))
		with patch("commera.taxes.regional.india.is_gst_registered", return_value=True):
			self.assertFalse(onboarding.is_gst_setup_failed(TEST_COMPANY))

	def test_failed_setup_can_be_retried(self):
		onboarding.set_setup_status("failed", "boom")
		with patch("frappe.is_setup_complete", return_value=False), patch("frappe.enqueue") as enqueue:
			self.assertEqual(onboarding_api.get_setup_status(), {"status": "failed", "error": "boom"})
			result = onboarding_api.start_store_setup(**STORE)

		self.assertEqual(result["status"], "running")
		enqueue.assert_called_once()

	def test_running_without_a_job_reports_failed(self):
		onboarding.set_setup_status("running")
		with patch("commera.setup.onboarding.is_job_enqueued", return_value=False):
			status = onboarding.get_setup_status()

		self.assertEqual(status["status"], "failed")
		self.assertTrue(status["error"])

	def test_running_while_the_job_waits_for_the_request_to_commit_is_still_running(self):
		with patch("frappe.enqueue"):
			onboarding.queue_store_setup({"company_name": STORE["store_name"]})
		self.addCleanup(frappe.cache.delete_value, onboarding.SETUP_QUEUEING_CACHE_KEY)

		with patch("commera.setup.onboarding.is_job_enqueued", return_value=False):
			self.assertEqual(onboarding.get_setup_status(), {"status": "running", "error": None})
			frappe.cache.delete_value(onboarding.SETUP_QUEUEING_CACHE_KEY)
			self.assertEqual(onboarding.get_setup_status()["status"], "failed")

	@patch("frappe.enqueue")
	@patch("frappe.is_setup_complete", return_value=False)
	def test_rejects_invalid_store_details(self, _setup_complete, _enqueue):
		for override in (
			{"store_name": "  "},
			{"country": "Atlantis"},
			{"time_zone": "Mars/Base"},
			{"chart_of_accounts": "Nonexistent Chart"},
			{"fiscal_year_start_month": 13},
			{"company_abbr": TEST_ABBR},
		):
			with self.subTest(override=override), self.assertRaises(frappe.ValidationError):
				onboarding_api.start_store_setup(**{**STORE, **override})

	def test_job_failure_is_recorded_with_its_reason(self):
		with (
			patch("commera.setup.onboarding.run_frappe_setup", side_effect=RuntimeError("no company")),
			patch.object(frappe.db, "rollback"),
			patch("frappe.log_error"),
			patch("frappe.publish_realtime") as publish,
		):
			onboarding.run_store_setup({"company_name": "Zz Missing"})

		with patch("frappe.is_setup_complete", return_value=False):
			status = onboarding.get_setup_status()
		self.assertEqual(status["status"], "failed")
		self.assertIn("no company", status["error"])
		self.assertEqual(publish.call_args.args[0], onboarding.SETUP_REALTIME_EVENT)
		self.assertEqual(publish.call_args.args[1]["status"], "failed")

	def test_the_job_reports_each_stage_while_it_runs(self):
		onboarding.set_setup_status("running")
		polled = []

		def poll(*args, **kwargs):
			polled.append(onboarding_api.get_setup_status()["stage"])

		with (
			patch("commera.setup.onboarding.is_job_enqueued", return_value=True),
			patch("commera.setup.onboarding.run_frappe_setup", side_effect=poll),
			patch("commera.setup.onboarding.get_or_create_selling_price_list"),
			patch("commera.setup.onboarding.seed_commera_settings", side_effect=poll),
			patch("commera.setup.onboarding.create_payment_modes", side_effect=poll),
			patch("frappe.publish_realtime") as publish,
		):
			onboarding.run_store_setup({"company_name": "Zz Staged", "currency": "INR"})

		self.assertEqual(polled, ["company", "storefront", "payments"])
		published = [
			call.args[1].get("stage")
			for call in publish.call_args_list
			if call.args[0] == onboarding.SETUP_REALTIME_EVENT
		]
		self.assertEqual(published, ["company", "storefront", "payments", None])

	def test_new_store_sells_from_its_own_sale_price_list(self):
		fields = ["company", "default_price_list", "sale_price_list", "ecommerce_warehouse"]
		saved = frappe.db.get_value(SETTINGS, SETTINGS, fields, as_dict=True)
		self.addCleanup(frappe.db.set_single_value, SETTINGS, saved)
		currency = frappe.db.get_value("Company", TEST_COMPANY, "default_currency")
		with (
			patch("commera.setup.onboarding.run_frappe_setup"),
			patch("commera.setup.onboarding.create_payment_modes"),
			patch("frappe.publish_realtime"),
		):
			onboarding.run_store_setup({"company_name": TEST_COMPANY, "currency": currency})

		sale_price_list = frappe.db.get_single_value(SETTINGS, "sale_price_list")
		self.assertEqual(sale_price_list, f"{TEST_COMPANY} Sale")
		self.assertEqual(
			frappe.db.get_value("Price List", sale_price_list, ["selling", "enabled", "currency"]),
			(1, 1, currency),
		)

	def test_new_store_starts_with_draft_policy_pages_once(self):
		routes = list(DEFAULT_PAGES)
		self.addCleanup(frappe.db.rollback)
		remove_policy_pages()
		frappe.db.set_single_value(SETTINGS, "store_name", "Zz Policy Store")
		currency = frappe.db.get_value("Company", TEST_COMPANY, "default_currency")

		for _run in range(2):
			with (
				patch("commera.setup.onboarding.run_frappe_setup"),
				patch("commera.setup.onboarding.create_payment_modes"),
				patch("frappe.publish_realtime"),
			):
				onboarding.run_store_setup({"company_name": TEST_COMPANY, "currency": currency})

		pages = frappe.get_all(
			DOCTYPE,
			filters={"route": ["in", routes]},
			fields=["name", "route", "published", "content"],
			order_by="route",
		)
		self.assertEqual(
			[(page.name, page.route, page.published) for page in pages],
			[("Privacy Policy", "privacy-policy", 0), ("Return Policy", "return-policy", 0)],
		)
		for page in pages:
			self.assertIn("Zz Policy Store", page.content)
			self.assertIn("[contact email]", page.content)

	def test_a_page_already_on_a_policy_route_is_kept(self):
		self.addCleanup(frappe.db.rollback)
		remove_policy_pages()
		own_page = frappe.new_doc(DOCTYPE)
		own_page.name = "Zz Our Privacy"
		own_page.route = "privacy-policy"
		own_page.content = "<p>Our own words</p>"
		own_page.insert()

		add_default_pages()

		self.assertEqual(
			frappe.get_all(DOCTYPE, filters={"route": "privacy-policy"}, pluck="name"),
			["Zz Our Privacy"],
		)
		self.assertEqual(frappe.db.get_value(DOCTYPE, "Zz Our Privacy", "published"), 1)
		self.assertTrue(frappe.db.exists(DOCTYPE, {"route": "return-policy", "published": 0}))

	def test_a_differently_cased_policy_title_does_not_break_setup(self):
		self.addCleanup(frappe.db.rollback)
		remove_policy_pages()
		own_page = frappe.new_doc(DOCTYPE)
		own_page.name = "privacy policy"
		own_page.route = "our-privacy"
		own_page.content = "<p>Our own words</p>"
		own_page.insert()

		add_default_pages()

		self.assertFalse(frappe.db.exists(DOCTYPE, {"route": "privacy-policy"}))
		self.assertTrue(frappe.db.exists(DOCTYPE, {"route": "return-policy", "published": 0}))

	def test_post_setup_tasks_enqueue_on_the_short_queue_outside_tests(self):
		previous = frappe.flags.in_test
		self.addCleanup(setattr, frappe.flags, "in_test", previous)
		frappe.flags.in_test = False
		with patch("frappe.enqueue") as enqueue:
			onboarding.enqueue_post_setup_tasks(include_default_pages=True)
			onboarding.enqueue_post_setup_tasks(include_default_pages=False)

		self.assertEqual(enqueue.call_count, 2)
		enqueue.assert_any_call(
			onboarding.run_post_setup_tasks,
			queue="short",
			job_id=onboarding.POST_SETUP_JOB_ID,
			deduplicate=True,
			enqueue_after_commit=True,
			include_default_pages=True,
		)
		enqueue.assert_any_call(
			onboarding.run_post_setup_tasks,
			queue="short",
			job_id=onboarding.SETUP_WIZARD_POST_JOB_ID,
			deduplicate=True,
			enqueue_after_commit=True,
			include_default_pages=False,
		)

		frappe.flags.in_test = True
		with (
			patch("frappe.enqueue") as enqueue,
			patch("commera.setup.onboarding.run_post_setup_tasks") as run_tasks,
		):
			onboarding.enqueue_post_setup_tasks(include_default_pages=True)

		enqueue.assert_not_called()
		run_tasks.assert_called_once_with(include_default_pages=True)

	def test_setup_wizard_hook_defers_cleanup_for_desk_and_skips_during_store_setup(self):
		with patch("commera.setup.onboarding.enqueue_post_setup_tasks") as enqueue_tasks:
			onboarding.queue_setup_wizard_post_tasks()
		enqueue_tasks.assert_called_once_with(include_default_pages=False)

		previous = frappe.flags.get("commera_in_store_setup")
		self.addCleanup(setattr, frappe.flags, "commera_in_store_setup", previous)
		frappe.flags.commera_in_store_setup = True
		with patch("commera.setup.onboarding.enqueue_post_setup_tasks") as enqueue_tasks:
			onboarding.queue_setup_wizard_post_tasks()
		enqueue_tasks.assert_not_called()

	def test_failed_store_setup_does_not_enqueue_post_setup_tasks(self):
		with (
			patch("commera.setup.onboarding.run_frappe_setup", side_effect=RuntimeError("boom")),
			patch.object(frappe.db, "rollback"),
			patch("frappe.log_error"),
			patch("frappe.publish_realtime"),
			patch("commera.setup.onboarding.enqueue_post_setup_tasks") as enqueue_tasks,
		):
			onboarding.run_store_setup({"company_name": "Zz Missing"})

		enqueue_tasks.assert_not_called()
		self.assertFalse(frappe.flags.get("commera_in_store_setup"))

	def test_post_setup_tasks_drop_colour_and_optional_default_pages(self):
		from commera.catalog.swatches import DUPLICATE_COLOUR_ATTRIBUTE

		self.addCleanup(frappe.db.rollback)
		remove_policy_pages()
		if not frappe.db.exists("Item Attribute", DUPLICATE_COLOUR_ATTRIBUTE):
			frappe.get_doc(
				{
					"doctype": "Item Attribute",
					"attribute_name": DUPLICATE_COLOUR_ATTRIBUTE,
					"item_attribute_values": [{"attribute_value": "Red", "abbr": "RED"}],
				}
			).insert(ignore_permissions=True)

		onboarding.run_post_setup_tasks(include_default_pages=False)

		self.assertFalse(frappe.db.exists("Item Attribute", DUPLICATE_COLOUR_ATTRIBUTE))
		self.assertFalse(frappe.db.exists(DOCTYPE, {"route": ["in", list(DEFAULT_PAGES)]}))

		onboarding.run_post_setup_tasks(include_default_pages=True)
		self.assertEqual(frappe.db.count(DOCTYPE, {"route": ["in", list(DEFAULT_PAGES)]}), 2)

	def test_add_payment_mode_attaches_company_account_on_insert_and_skips_existing(self):
		from commera.commera_payment_gateways.payment_modes import add_payment_mode

		self.addCleanup(frappe.db.rollback)
		mode_name = f"Zz Fast Mode {frappe.generate_hash(length=6)}"
		company = frappe.db.get_single_value(SETTINGS, "company") or TEST_COMPANY
		cash_account = get_company_account(company, "default_cash_account")

		add_payment_mode(mode_name, "Bank", account=(company, cash_account))

		self.assertEqual(
			frappe.get_all(
				"Mode of Payment Account",
				filters={"parent": mode_name, "company": company},
				pluck="default_account",
			),
			[cash_account],
		)
		with patch("frappe.get_doc", side_effect=AssertionError("should not reload existing payment mode")):
			add_payment_mode(mode_name, "Bank", account=(company, cash_account))

	def test_add_payment_mode_handles_concurrent_duplicate_insert_without_duplicate_accounts(self):
		from commera.commera_payment_gateways.payment_modes import add_payment_mode

		self.addCleanup(frappe.db.rollback)
		mode_name = f"Zz Race Mode {frappe.generate_hash(length=6)}"
		company = frappe.db.get_single_value(SETTINGS, "company") or TEST_COMPANY
		cash_account = get_company_account(company, "default_cash_account")

		frappe.get_doc(
			{"doctype": "Mode of Payment", "mode_of_payment": mode_name, "enabled": True, "type": "Bank"}
		).insert(ignore_permissions=True)

		real_exists = frappe.db.exists

		def miss_mode_once(doctype, *args, **kwargs):
			if doctype == "Mode of Payment" and args == (mode_name,):
				return None
			return real_exists(doctype, *args, **kwargs)

		# First race: parent exists without account, so duplicate insert falls back to locked append.
		with patch.object(frappe.db, "exists", side_effect=miss_mode_once):
			add_payment_mode(mode_name, "Bank", account=(company, cash_account))
		# Second race: parent and account already exist, so duplicate insert must not add a second child row.
		with patch.object(frappe.db, "exists", side_effect=miss_mode_once):
			add_payment_mode(mode_name, "Bank", account=(company, cash_account))

		accounts = frappe.get_all(
			"Mode of Payment Account",
			filters={"parent": mode_name, "company": company},
			pluck="default_account",
		)
		self.assertEqual(accounts, [cash_account])
		frappe.get_doc("Mode of Payment", mode_name).save(ignore_permissions=True)


class SetupStatusAcrossRequestsTestCase(IntegrationTestCase):
	def setUp(self):
		saved = frappe.db.get_value(SETTINGS, SETTINGS, ["store_setup_status", "store_setup_error"])
		self.addCleanup(self.restore_status, *saved)
		frappe.cache.delete_value(onboarding.SETUP_QUEUEING_CACHE_KEY)
		onboarding.set_setup_status("running")
		frappe.db.commit()

	def restore_status(self, status, error):
		frappe.db.rollback()
		onboarding.set_setup_status(status, error)
		frappe.db.commit()

	def get_status_after_the_job_commits(self, status, error=None):
		from commera.platform.db import retry_on_deadlock

		self.assertEqual(frappe.db.get_single_value(SETTINGS, "store_setup_status", cache=False), "running")
		run_in_another_request(lambda: onboarding.set_setup_status(status, error))
		with (
			patch("commera.setup.onboarding.is_job_enqueued", return_value=False),
			patch("frappe.is_setup_complete", return_value=False),
		):
			read_status = (
				retry_on_deadlock(onboarding.get_setup_status)
				if frappe.db.db_type == "postgres"
				else onboarding.get_setup_status
			)
			return read_status()

	def test_a_job_that_finished_after_the_poll_began_is_done(self):
		self.assertEqual(self.get_status_after_the_job_commits("done"), {"status": "done", "error": None})

	def test_a_job_that_failed_after_the_poll_began_keeps_its_reason(self):
		self.assertEqual(
			self.get_status_after_the_job_commits("failed", "Store setup failed: boom"),
			{"status": "failed", "error": "Store setup failed: boom"},
		)


class OnboardingAccessTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.store_admin = self.make_user("zz-onboarding-admin@example.com", COMMERA_ADMIN)
		self.owner = self.make_user("zz-onboarding-owner@example.com", "System Manager")
		frappe.db.set_single_value(SETTINGS, "onboarding_completed", 0)

	def tearDown(self):
		frappe.set_user("Administrator")

	def make_user(self, email, role):
		if not frappe.db.exists("User", email):
			user = frappe.new_doc("User")
			user.email, user.first_name = email, "Zz"
			user.flags.no_welcome_mail = True
			user.insert(ignore_permissions=True)
			user.add_roles(role)
		return email

	def test_store_admin_without_system_manager_is_refused(self):
		frappe.set_user(self.store_admin)
		calls = (
			onboarding_api.get_onboarding,
			onboarding_api.get_setup_status,
			onboarding_api.complete_onboarding,
			lambda: onboarding_api.save_profile("Zz Name"),
			lambda: onboarding_api.start_store_setup(**STORE),
			lambda: onboarding_api.save_brand(brand_logo=""),
		)
		for call in calls:
			with self.subTest(call=call), self.assertRaises(frappe.PermissionError):
				call()

	def test_boot_flags_pending_onboarding_for_system_manager_only(self):
		frappe.set_user(self.owner)
		self.assertTrue(get_boot().onboarding_pending)

		frappe.set_user(self.store_admin)
		self.assertFalse(get_boot().onboarding_pending)

		frappe.set_user(self.owner)
		onboarding_api.complete_onboarding()
		self.assertFalse(get_boot().onboarding_pending)

	def open_desk(self, user, path):
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		frappe.local.request = Request(EnvironBuilder(path=path).get_environ())
		frappe.flags.redirect_location = None
		frappe.set_user(user)
		with patch.object(onboarding.frappe, "is_setup_complete", return_value=False):
			try:
				onboarding.redirect_from_desk_before_setup(frappe._dict())
			except frappe.Redirect:
				return frappe.flags.redirect_location

	def test_owner_is_sent_to_onboarding_from_desk_and_the_wizard(self):
		for path in ("/desk", "/desk/setup-wizard", "/desk/user"):
			with self.subTest(path=path):
				self.assertEqual(self.open_desk(self.owner, path), "/commera")

	def test_other_desk_users_see_setup_pending_message(self):
		location = self.open_desk(self.store_admin, "/desk")

		self.assertTrue(location.startswith("/message?"))
		self.assertIn("Ask a site admin to finish setup.", parse_qs(urlsplit(location).query)["message"][0])

	def test_desk_opens_once_onboarding_is_done(self):
		frappe.db.set_single_value(SETTINGS, "onboarding_completed", 1)

		self.assertIsNone(self.open_desk(self.owner, "/desk/setup-wizard"))
		self.assertIsNone(self.open_desk(self.store_admin, "/desk"))

	def test_desk_opens_on_a_site_already_set_up(self):
		frappe.local.request = Request(EnvironBuilder(path="/desk").get_environ())
		self.addCleanup(setattr, frappe.local, "request", None)
		frappe.set_user(self.owner)

		self.assertTrue(frappe.is_setup_complete())
		self.assertIsNone(onboarding.redirect_from_desk_before_setup(frappe._dict()))

	def test_usage_data_is_on_until_setup_starts(self):
		frappe.db.set_single_value("System Settings", "enable_telemetry", 0)
		with patch("frappe.is_setup_complete", return_value=False):
			for status, expected in (("", True), ("running", False), ("failed", False)):
				onboarding.set_setup_status(status)
				with self.subTest(status=status):
					self.assertIs(onboarding_api.get_onboarding()["enable_telemetry"], expected)

	def test_an_existing_site_keeps_its_usage_data_choice(self):
		onboarding.set_setup_status("")
		for choice in (0, 1):
			frappe.db.set_single_value("System Settings", "enable_telemetry", choice)
			with self.subTest(choice=choice), patch("frappe.is_setup_complete", return_value=True):
				self.assertIs(onboarding_api.get_onboarding()["enable_telemetry"], bool(choice))

	def test_get_onboarding_prefills_from_system_settings(self):
		frappe.set_user(self.owner)
		data = onboarding_api.get_onboarding()

		self.assertEqual(data["country"], frappe.db.get_single_value("System Settings", "country"))
		self.assertEqual(data["email"], self.owner)
		self.assertIn(data["setup"]["status"], ("idle", "running", "done", "failed"))
		self.assertTrue(1 <= data["fiscal_year_start_month"] <= 12)
		self.assertIn("Standard", data["options"]["charts_of_accounts"])
		self.assertIn("India", data["options"]["countries"])
		self.assertIn("Asia/Kolkata", data["options"]["time_zones"])

	def test_country_defaults_follow_the_picked_country(self):
		frappe.set_user(self.owner)
		defaults = onboarding_api.get_country_defaults("United Kingdom")

		self.assertEqual(defaults["currency"], "GBP")
		self.assertEqual(defaults["time_zone"], "Europe/London")
		self.assertEqual(defaults["fiscal_year_start_month"], 4)
		self.assertIn("Standard", defaults["charts_of_accounts"])

	def test_save_profile_splits_name_and_sets_password(self):
		frappe.set_user(self.owner)
		result = onboarding_api.save_profile("Zz Owner Name", password="Zz-onboarding-Pass-9123!")

		self.assertEqual(result["full_name"], "Zz Owner Name")
		self.assertEqual(
			frappe.db.get_value("User", self.owner, ["first_name", "last_name"]), ("Zz", "Owner Name")
		)
		self.assertTrue(onboarding.has_password(self.owner))

	def test_owner_without_a_password_on_frappe_cloud_is_asked_for_one(self):
		cloud_site = {"pilot_endpoint": "https://pilot.example.test", "pilot_auth_token": "token"}
		with patch.dict(frappe.local.conf, cloud_site):
			self.assertTrue(onboarding.needs_password_setup(self.owner))

			frappe.set_user(self.owner)
			onboarding_api.save_profile("Zz Owner", password="Zz-onboarding-Pass-9123!")
			self.assertFalse(onboarding.needs_password_setup(self.owner))

	def test_save_brand(self):
		frappe.set_user(self.owner)
		self.assertEqual(
			onboarding_api.save_brand(brand_logo="/files/brand.png"), {"brand_logo": "/files/brand.png"}
		)


class InstallOnSiteInUseTestCase(IntegrationTestCase):
	"""Commera installed on a site whose Frappe setup already ran, next to people using ERPNext."""

	def setUp(self):
		frappe.set_user("Administrator")
		system_default = frappe.db.get_single_value("System Settings", "default_app")
		user_default = frappe.db.get_value("User", "Administrator", "default_app")
		company = frappe.db.get_single_value(SETTINGS, "company")
		self.addCleanup(frappe.db.set_single_value, "System Settings", "default_app", system_default)
		self.addCleanup(frappe.db.set_value, "User", "Administrator", "default_app", user_default)
		self.addCleanup(frappe.db.set_single_value, SETTINGS, "company", company)
		frappe.db.set_single_value("System Settings", "default_app", "")
		frappe.db.set_value("User", "Administrator", "default_app", "")

	def test_fresh_site_lands_everyone_on_commera(self):
		with patch("frappe.is_setup_complete", return_value=False):
			set_default_app()

		self.assertEqual(frappe.db.get_single_value("System Settings", "default_app"), "commera")

	def test_site_in_use_keeps_its_landing_page(self):
		set_default_app()

		self.assertFalse(frappe.db.get_single_value("System Settings", "default_app"))

	def test_a_chosen_default_is_kept(self):
		frappe.db.set_single_value("System Settings", "default_app", "erpnext")
		with patch("frappe.is_setup_complete", return_value=False):
			set_default_app()

		self.assertEqual(frappe.db.get_single_value("System Settings", "default_app"), "erpnext")

	def test_finishing_onboarding_lands_only_the_owner_on_commera(self):
		onboarding_api.complete_onboarding()

		self.assertEqual(frappe.db.get_value("User", "Administrator", "default_app"), "commera")
		self.assertFalse(frappe.db.get_single_value("System Settings", "default_app"))

	def test_owner_keeps_their_own_choice(self):
		frappe.db.set_value("User", "Administrator", "default_app", "erpnext")
		onboarding_api.complete_onboarding()

		self.assertEqual(frappe.db.get_value("User", "Administrator", "default_app"), "erpnext")

	def test_no_owner_default_where_the_site_already_lands_on_commera(self):
		frappe.db.set_single_value("System Settings", "default_app", "commera")
		onboarding_api.complete_onboarding()

		self.assertFalse(frappe.db.get_value("User", "Administrator", "default_app"))

	def test_store_step_fills_the_rest_for_a_company_already_chosen(self):
		warehouse = frappe.db.get_single_value(SETTINGS, "ecommerce_warehouse")
		self.addCleanup(frappe.db.set_single_value, SETTINGS, "ecommerce_warehouse", warehouse)
		frappe.db.set_single_value(SETTINGS, {"company": TEST_COMPANY, "ecommerce_warehouse": ""})
		onboarding_api.start_store_setup(**STORE)

		self.assertEqual(frappe.db.get_single_value(SETTINGS, "company"), TEST_COMPANY)
		self.assertEqual(
			frappe.db.get_single_value(SETTINGS, "ecommerce_warehouse"),
			onboarding.get_company_warehouse(TEST_COMPANY),
		)


class ExistingStorePicksTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.savepoint(FIXTURE_SAVEPOINT)
		make_other_company()

	@classmethod
	def tearDownClass(cls):
		frappe.db.rollback(save_point=FIXTURE_SAVEPOINT)
		super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint(TEST_SAVEPOINT)
		self.addCleanup(frappe.db.rollback, save_point=TEST_SAVEPOINT)
		fields = (
			"company",
			"default_price_list",
			"sale_price_list",
			"ecommerce_warehouse",
			"store_setup_status",
			"store_name",
		)
		frappe.db.set_single_value(SETTINGS, {field: "" for field in fields})
		frappe.db.set_single_value("Global Defaults", "default_company", TEST_COMPANY)

	def adopted(self):
		return frappe.db.get_value(
			SETTINGS,
			None,
			["company", "default_price_list", "sale_price_list", "ecommerce_warehouse"],
			as_dict=True,
		)

	def test_several_companies_and_no_default_is_refused(self):
		frappe.db.set_single_value("Global Defaults", "default_company", "")
		with patch("frappe.enqueue") as enqueue, self.assertRaises(frappe.MandatoryError):
			onboarding_api.start_store_setup(**STORE)

		enqueue.assert_not_called()
		self.assertFalse(frappe.db.get_single_value(SETTINGS, "company"))

	def test_the_default_company_sells_with_its_defaults(self):
		with patch("frappe.enqueue") as enqueue:
			status = onboarding_api.start_store_setup(**STORE, price_list="Standard Selling")

		self.assertEqual(status["status"], "done")
		self.assertNotIn(onboarding.run_store_setup, [call.args[0] for call in enqueue.call_args_list])
		self.assertEqual(
			self.adopted(),
			{
				"company": TEST_COMPANY,
				"default_price_list": "Standard Selling",
				"sale_price_list": "Zz Onboarding Store Sale",
				"ecommerce_warehouse": onboarding.get_company_warehouse(TEST_COMPANY),
			},
		)
		self.assertEqual(
			frappe.db.get_value("Price List", "Zz Onboarding Store Sale", ["selling", "enabled", "currency"]),
			(1, 1, frappe.db.get_value("Company", TEST_COMPANY, "default_currency")),
		)
		self.assertFalse(frappe.db.exists("Item Price", {"price_list": "Zz Onboarding Store Sale"}))

	def test_an_adopted_store_starts_with_policy_drafts(self):
		remove_policy_pages()
		frappe.db.set_single_value(SETTINGS, "onboarding_completed", 0)
		onboarding_api.start_store_setup(**STORE, price_list="Standard Selling")

		self.assertEqual(
			sorted(
				frappe.get_all(DOCTYPE, filters={"route": ["in", list(DEFAULT_PAGES)]}, pluck="published")
			),
			[0, 0],
		)

	def test_a_finished_store_does_not_get_deleted_drafts_back(self):
		remove_policy_pages()
		frappe.db.set_single_value(SETTINGS, "onboarding_completed", 1)
		onboarding_api.start_store_setup(**STORE, price_list="Standard Selling")

		self.assertFalse(frappe.db.exists(DOCTYPE, {"route": ["in", list(DEFAULT_PAGES)]}))

	def test_several_price_lists_need_a_pick(self):
		self.assertGreater(len(onboarding.get_selling_price_lists("Zz Onboarding Store", "INR")), 1)
		with self.assertRaises(frappe.MandatoryError):
			onboarding_api.start_store_setup(**STORE)

	def test_the_only_price_list_in_the_company_currency_is_used(self):
		price_list = frappe.qb.DocType("Price List")
		frappe.qb.update(price_list).set(price_list.enabled, 0).where(
			(price_list.currency == "USD") & (price_list.name != FOREIGN_PRICE_LIST)
		).run()
		self.assertEqual(
			[row.name for row in onboarding.get_selling_price_lists("Zz Onboarding Store", "USD")],
			[FOREIGN_PRICE_LIST],
		)
		onboarding_api.start_store_setup(**STORE, company=OTHER_COMPANY)

		adopted = self.adopted()
		self.assertEqual(
			(adopted.company, adopted.default_price_list, adopted.ecommerce_warehouse),
			(OTHER_COMPANY, FOREIGN_PRICE_LIST, OTHER_WAREHOUSE),
		)

	def test_a_company_with_no_price_list_or_warehouse_gets_its_own(self):
		self.assertFalse(onboarding.get_selling_price_lists(None, BARE_CURRENCY))
		onboarding_api.start_store_setup(**STORE, company=BARE_COMPANY)

		adopted = self.adopted()
		self.assertEqual(
			(adopted.default_price_list, adopted.sale_price_list, adopted.ecommerce_warehouse),
			("Zz Onboarding Store Selling", "Zz Onboarding Store Sale", "commera_store - ZZOBC"),
		)
		self.assertEqual(
			frappe.db.get_value("Price List", "Zz Onboarding Store Selling", "currency"), BARE_CURRENCY
		)
		self.assertEqual(frappe.db.get_value("Warehouse", "commera_store - ZZOBC", "company"), BARE_COMPANY)

	def test_a_second_run_keeps_the_first_picks(self):
		onboarding_api.start_store_setup(**STORE, price_list=SALE_PRICE_LIST)
		first = self.adopted()
		onboarding_api.start_store_setup(**STORE)

		self.assertEqual(self.adopted(), first)
		self.assertEqual(first.default_price_list, SALE_PRICE_LIST)

	def test_the_picked_warehouse_is_saved_and_another_companys_is_refused(self):
		warehouse = frappe.new_doc("Warehouse", warehouse_name="Zz Online", company=TEST_COMPANY).insert()
		frappe.db.set_single_value(SETTINGS, "company", TEST_COMPANY)
		store = onboarding_api.get_onboarding()["existing_store"]
		self.assertIn(warehouse.name, [row.name for row in store["warehouses"]])
		self.assertEqual(store["warehouse"], onboarding.get_company_warehouse(TEST_COMPANY))

		onboarding_api.start_store_setup(**STORE, price_list="Standard Selling", warehouse=warehouse.name)
		self.assertEqual(self.adopted().ecommerce_warehouse, warehouse.name)
		with self.assertRaises(frappe.ValidationError):
			onboarding_api.start_store_setup(
				**STORE, price_list="Standard Selling", warehouse=OTHER_WAREHOUSE
			)

	def test_price_list_in_another_currency_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			onboarding_api.start_store_setup(**STORE, price_list=FOREIGN_PRICE_LIST)

		self.assertFalse(frappe.db.get_single_value(SETTINGS, "default_price_list"))

	def test_a_saved_warehouse_of_another_company_is_replaced(self):
		frappe.db.set_single_value(SETTINGS, "ecommerce_warehouse", OTHER_WAREHOUSE)
		onboarding_api.start_store_setup(**STORE, price_list="Standard Selling")

		self.assertEqual(self.adopted().ecommerce_warehouse, onboarding.get_company_warehouse(TEST_COMPANY))

	def test_get_onboarding_shows_the_real_company(self):
		frappe.db.set_single_value(SETTINGS, "company", TEST_COMPANY)
		data = onboarding_api.get_onboarding()

		self.assertEqual(data["company_abbr"], TEST_ABBR)
		self.assertEqual(
			data["chart_of_accounts"], frappe.db.get_value("Company", TEST_COMPANY, "chart_of_accounts")
		)
		store = data["existing_store"]
		self.assertEqual(store["company"], TEST_COMPANY)
		self.assertIn(TEST_COMPANY, [company.name for company in store["companies"]])
		self.assertIn("Standard Selling", [price_list.name for price_list in store["price_lists"]])

	def test_the_store_sale_list_is_never_offered_as_its_price_list(self):
		frappe.db.set_single_value(
			SETTINGS, {"store_name": "Zz Onboarding Store", "sale_price_list": SALE_PRICE_LIST}
		)
		price_lists = [row.name for row in onboarding_api.get_onboarding()["existing_store"]["price_lists"]]

		self.assertNotIn(SALE_PRICE_LIST, price_lists)
		self.assertIn("Standard Selling", price_lists)

	def test_a_store_commera_set_up_has_no_existing_store(self):
		frappe.db.set_single_value(SETTINGS, "store_setup_status", "done")

		self.assertIsNone(onboarding_api.get_onboarding()["existing_store"])

	def test_a_time_zone_names_its_country(self):
		self.assertEqual(onboarding.get_country_for_time_zone("Asia/Kolkata"), "India")
		self.assertEqual(onboarding.get_country_for_time_zone("Asia/Calcutta"), "India")
		self.assertEqual(onboarding.get_country_for_time_zone("Europe/London"), "United Kingdom")
		self.assertEqual(onboarding.get_country_for_time_zone("America/Denver"), "United States")
		self.assertIsNone(onboarding.get_country_for_time_zone("UTC"))
		self.assertIsNone(onboarding.get_country_for_time_zone("Mars/Olympus"))
		self.assertIsNone(onboarding.get_country_for_time_zone(None))

	def test_a_new_store_starts_in_the_browser_country(self):
		idle = {"status": "idle", "error": None}
		with (
			patch("frappe.is_setup_complete", return_value=False),
			patch("commera.setup.onboarding.get_setup_status", return_value=idle),
		):
			data = onboarding_api.get_onboarding(time_zone="Europe/London")
			unknown = onboarding_api.get_onboarding(time_zone="Mars/Olympus")

		self.assertEqual(
			(data["country"], data["currency"], data["time_zone"]), ("United Kingdom", "GBP", "Europe/London")
		)
		self.assertEqual(
			data["fiscal_year_start_month"], onboarding.get_fiscal_year_start_month("United Kingdom")
		)
		system_settings = frappe.get_single("System Settings")
		self.assertEqual(
			(unknown["country"], unknown["currency"], unknown["time_zone"]),
			(system_settings.country, system_settings.currency, system_settings.time_zone),
		)

	def test_a_store_already_set_up_keeps_its_country(self):
		data = onboarding_api.get_onboarding(time_zone="Europe/London")
		self.assertEqual(data["country"], frappe.db.get_single_value("System Settings", "country"))

	def test_a_fresh_site_has_no_existing_store(self):
		with patch("frappe.is_setup_complete", return_value=False):
			data = onboarding_api.get_onboarding()

		self.assertIsNone(data["existing_store"])
		self.assertEqual(data["chart_of_accounts"], onboarding.DEFAULT_CHART_OF_ACCOUNTS)
