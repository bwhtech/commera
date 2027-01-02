# Copyright (c) 2026, company@bwhstudios.com and Contributors

import importlib.util
import inspect
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.api.admin.catalog import create_product
from commera.api.admin.discounts import EDITABLE_FIELDS, TABLES, save_discount
from commera.api.admin.gift_cards import bulk_issue_gift_cards, issue_gift_card
from commera.api.admin.orders import ORDER_TABS
from commera.api.admin.theme_files import check_theme
from commera.automation.flow_skills import COMMERA_FLOW_SKILLS, enable_commera_flow_skill
from commera.gift_cards.bulk import CSV_CACHE_PREFIX, JOB_CACHE_PREFIX
from commera.plugins.custom import get_custom_plugins, has_studio_islands
from commera.shop_themes.theme_css import can_build_css
from commera.tests.test_admin_orders import ITEM_GROUP, make_test_sales_order
from commera.www import commera as dashboard

HAS_FLOW = importlib.util.find_spec("frappe.flow") is not None
if HAS_FLOW:
	from frappe.flow.assistant.assistant import ASSISTANT_AGENT_NAME, sync_builtin_assistant
	from frappe.flow.doctype.flow_skill.flow_skill import sync_skills
	from frappe.flow.lib.tool import ToolContext
	from frappe.flow.tools.builtins import call_api, create, delete, update

READ_APIS = (
	"commera.api.admin.catalog.get_products",
	"commera.api.admin.catalog.get_product",
	"commera.api.admin.catalog.get_top_products",
	"commera.api.admin.catalog.get_pricing_rows",
	"commera.api.admin.orders.get_orders",
	"commera.api.admin.orders.get_order",
	"commera.api.admin.orders.get_overview",
	"commera.api.admin.inventory.get_inventory",
	"commera.api.admin.inventory.get_stock_movements",
	"commera.api.admin.discounts.get_discounts",
	"commera.api.admin.discounts.get_discount",
	"commera.api.admin.gift_cards.get_gift_cards",
	"commera.api.admin.gift_cards.get_gift_card",
	"commera.api.admin.gift_cards.get_gift_card_settings",
	"commera.api.admin.gift_cards.preview_breakage",
	"commera.api.admin.gift_cards.get_bulk_gift_card_job",
	"commera.api.admin.analytics.get_revenue_report",
	"commera.api.admin.analytics.get_inventory_report",
	"commera.api.admin.analytics.get_storefront_report",
	"commera.api.admin.customer_emails.get_email_template_options",
	"commera.api.admin.analytics.get_analytics_settings",
	"commera.api.admin.theme.get_editor_data",
	"commera.api.admin.theme_files.get_theme_files",
	"commera.api.admin.theme_files.get_theme_file",
	"commera.api.admin.theme_files.check_theme",
)
THEME_API_ARGS = {
	"commera.api.admin.theme_files.get_theme_files": {"theme": "Commera Standard"},
	"commera.api.admin.theme_files.get_theme_file": {
		"theme": "Commera Standard",
		"path": "sections/hero.html",
	},
	"commera.api.admin.theme_files.check_theme": {"theme": "Commera Standard"},
}
SKILLS_FOLDER = Path(frappe.get_app_path("commera")).parent / "skills"
SKILLS = tuple(f"commera/{path.parent.name}" for path in sorted(SKILLS_FOLDER.glob("*/SKILL.md")))
API_CALL = re.compile(r"`(?!commera\.format\.)((?:commera\.)?[\w.]+)\.(\w+)\(([^`]*)\)`")
READ_NAMES = ("get_", "list_", "search_", "test_discount", "preview_", "validate_", "match_")
ASKS_FIRST = (
	"commera.api.admin.imports.match_import_images",
	"commera.api.admin.customer_emails.get_email_preview",
)
DETAIL_APIS = (
	"commera.api.admin.catalog.get_product",
	"commera.api.admin.orders.get_order",
	"commera.api.admin.discounts.get_discount",
	"commera.api.admin.gift_cards.get_gift_card",
	"commera.api.admin.gift_cards.get_bulk_gift_card_job",
)
GIFT_CARD_WRITE_APIS = (
	"commera.api.admin.gift_cards.issue_gift_card",
	"commera.api.admin.gift_cards.update_gift_card",
	"commera.api.admin.gift_cards.credit_gift_card",
	"commera.api.admin.gift_cards.debit_gift_card",
	"commera.api.admin.gift_cards.freeze_gift_card",
	"commera.api.admin.gift_cards.unfreeze_gift_card",
	"commera.api.admin.gift_cards.disable_gift_card",
	"commera.api.admin.gift_cards.resend_notification",
	"commera.api.admin.gift_cards.create_gift_card_product",
	"commera.api.admin.gift_cards.save_gift_card_settings",
	"commera.api.admin.gift_cards.bulk_issue_gift_cards",
	"commera.api.admin.gift_cards.download_bulk_gift_card_csv",
	"commera.api.admin.gift_cards.confirm_bulk_gift_card_csv_download",
	"commera.api.admin.gift_cards.recognize_breakage",
)
GIFT_CARD_SECRET_KEYS = ("code", "code_secret", "code_hash", "public_token")


@unittest.skipUnless(HAS_FLOW, "Frappe Flow is not installed")
class TestFlowSkill(IntegrationTestCase):
	def setUp(self):
		frappe.db.rollback()

	def tearDown(self):
		frappe.db.rollback()

	def test_the_skill_syncs_as_a_flow_skill(self):
		synced = sync_skills()
		for skill in SKILLS:
			self.assertIn(skill, synced)
			self.assertEqual(frappe.db.get_value("Flow Skill", skill, "app"), "commera")

	def test_the_skill_is_user_invocable_and_visible_in_flow(self):
		enable_commera_flow_skill()
		for skill in SKILLS:
			self.assertEqual(frappe.db.get_value("Flow Skill", skill, "user_invocable"), 1)
		frappe.get_doc(
			{
				"doctype": "Flow Model",
				"title": f"ZZ Flow Model {frappe.generate_hash(length=6)}",
				"model_id": "openai/gpt-4o-mini",
				"enabled": 1,
			}
		).insert()
		sync_builtin_assistant()
		invocable = [
			row["name"] for row in frappe.get_doc("Flow Agent", ASSISTANT_AGENT_NAME).invocable_skills()
		]
		self.assertLessEqual(set(SKILLS), set(invocable))

	def test_reads_run_without_approval_and_writes_still_ask(self):
		for path in READ_APIS:
			self.assertFalse(call_api.requires_confirmation({"method": path}), path)
		for path, _args in skill_api_calls(read_skill_texts()):
			with self.subTest(path):
				is_read = path.rpartition(".")[2].startswith(READ_NAMES) and path not in ASKS_FIRST
				self.assertEqual(call_api.requires_confirmation({"method": path}), not is_read)
		for path in GIFT_CARD_WRITE_APIS:
			self.assertTrue(call_api.requires_confirmation({"method": path}), path)

	def test_the_skill_documents_gift_card_guardrails_and_apis(self):
		skill_path = Path(frappe.get_app_path("commera")).parent / "skills" / "gift-cards" / "SKILL.md"
		content = skill_path.read_text(encoding="utf-8")
		for expected in (
			"Commera Gift Card",
			"Commera Gift Card Transaction",
			"Commera Gift Card Hold",
			"Commera Gift Card Settings",
			"gift_cards.get_gift_cards",
			"gift_cards.get_gift_card",
			"gift_cards.get_gift_card_settings",
			"gift_cards.preview_breakage",
			"gift_cards.get_bulk_gift_card_job",
			"gift_cards.issue_gift_card",
			"gift_cards.credit_gift_card",
			"gift_cards.debit_gift_card",
			"gift_cards.freeze_gift_card",
			"gift_cards.unfreeze_gift_card",
			"gift_cards.disable_gift_card",
			"gift_cards.resend_notification",
			"gift_cards.create_gift_card_product",
			"gift_cards.bulk_issue_gift_cards",
			"gift_cards.download_bulk_gift_card_csv",
			"gift_cards.confirm_bulk_gift_card_csv_download",
			"request_key",
			"gift_cards.recognize_breakage",
		):
			self.assertIn(expected, content)
		self.assertRegex(content, r"(?i)once.*issue|issue.*once")
		self.assertRegex(content, r"(?i)never.*read|masked")

	def test_list_and_report_apis_run_in_a_read_only_transaction(self):
		ctx = ToolContext(session_id="test", agent="test", user=frappe.session.user, read_only=True)
		for path in READ_APIS:
			if path in DETAIL_APIS:
				continue
			with self.subTest(path):
				call_api(method=path, args=THEME_API_ARGS.get(path), ctx=ctx)

	def test_detail_apis_never_write(self):
		item_template = create_product(
			title=f"ZZ Flow Product {frappe.generate_hash(length=6)}", category=ITEM_GROUP, price=100
		)["name"]
		sales_order = make_test_sales_order().name
		discount = save_discount(
			{
				"method": "Code",
				"discount_type": "Amount Off Order",
				"value_type": "Percentage",
				"value": 10,
				"code": f"zz{frappe.generate_hash(length=6)}",
			}
		)["name"]
		gift_card = issue_gift_card(initial_value=50.0, post_gl=0)["gift_card"]["name"]
		bulk_job = bulk_issue_gift_cards(mode="generate", count=1, initial_value=25.0, post_gl=0)
		self.addCleanup(frappe.cache.delete_value, f"{JOB_CACHE_PREFIX}{bulk_job['job_token']}")
		if bulk_job.get("download_token"):
			self.addCleanup(frappe.cache.delete_value, f"{CSV_CACHE_PREFIX}{bulk_job['download_token']}")
		args_by_path = {
			"commera.api.admin.catalog.get_product": {"item_template": item_template},
			"commera.api.admin.orders.get_order": {"sales_order": sales_order},
			"commera.api.admin.discounts.get_discount": {"name": discount},
			"commera.api.admin.gift_cards.get_gift_card": {"name": gift_card},
			"commera.api.admin.gift_cards.get_bulk_gift_card_job": {"job_token": bulk_job["job_token"]},
		}
		self.assertEqual(set(args_by_path), set(DETAIL_APIS))

		for path, args in args_by_path.items():
			with self.subTest(path):
				writes_before = frappe.db.transaction_writes
				result = frappe.get_attr(path)(**args)
				self.assertEqual(frappe.db.transaction_writes, writes_before)
				if path == "commera.api.admin.gift_cards.get_gift_card":
					for secret_key in GIFT_CARD_SECRET_KEYS:
						self.assertNotIn(secret_key, result)

	def test_the_custom_plugin_steps_run_with_flow_tools(self):
		if not has_studio_islands():
			self.skipTest("Frappe has no Studio islands")
		ctx = ToolContext(session_id="test", agent="test", user=frappe.session.user)
		app = f"zz-flow-{frappe.generate_hash(length=6)}"

		create(
			doctype="Studio App",
			records=[
				{
					"app_title": "ZZ Flow Tracker",
					"app_name": app,
					"route": f"plugin-{app}",
					"publish_as_island": 1,
					"show_on_desktop": 0,
				}
			],
			ctx=ctx,
		)
		page = create(
			doctype="Studio Page",
			records=[{"studio_app": app, "page_title": "Tracker", "route": "/tracker"}],
			ctx=ctx,
		)["created"][0]
		plugin = create(
			doctype="Commera Custom Plugin",
			records=[{"title": "ZZ Flow Tracker", "icon": "repeat", "studio_app": app}],
			ctx=ctx,
		)["created"][0]
		self.assertEqual(self.get_plugin(plugin).state, "draft")
		self.assertEqual(frappe.db.get_value("Studio App", app, "app_home"), page)

		update(
			doctype="Commera Custom Plugin",
			names=[plugin],
			values={"share_with_users": 1, "hidden_pages": [page], "enabled": 0},
			ctx=ctx,
		)
		changed = self.get_plugin(plugin)
		self.assertEqual((changed.state, changed.hidden_pages), ("off", [page]))
		self.assertTrue(changed.share_with_users)

		delete(doctype="Commera Custom Plugin", names=[plugin], ctx=ctx)
		self.assertTrue(frappe.db.exists("Studio App", app))

	def get_plugin(self, name):
		return next(plugin for plugin in get_custom_plugins() if plugin.name == name)


def split_top_level(text: str) -> list[str]:
	parts, depth, current = [], 0, ""
	for char in text:
		if char in "[{(":
			depth += 1
		elif char in "]})":
			depth -= 1
		if char == "," and not depth:
			parts.append(current)
			current = ""
		else:
			current += char
	return [part.strip() for part in [*parts, current] if part.strip()]


def get_code_blocks(text, language):
	return re.findall(rf"```{language}\n(.*?)```", text, re.DOTALL)


def save_theme_file(theme, path, content):
	name = frappe.db.get_value("Shop Theme File", {"theme": theme, "path": path})
	entry = frappe.get_doc("Shop Theme File", name) if name else frappe.new_doc("Shop Theme File")
	entry.update({"theme": theme, "path": path, "content": content})
	entry.save()


def skill_api_calls(text: str) -> list[tuple[str, list[str]]]:
	"""Every `module.function(args)` the skill names, as a dotted path and its argument names."""
	return [
		(
			f"{module if module.startswith('commera.') else f'commera.api.admin.{module}'}.{function}",
			[arg.split("=")[0] for arg in split_top_level(args) if arg != "..."],
		)
		for module, function, args in API_CALL.findall(text)
	]


def read_skill_texts() -> str:
	return "\n".join(path.read_text() for path in sorted(SKILLS_FOLDER.glob("*/*.md")))


class TestSkillMatchesTheCode(IntegrationTestCase):
	"""The skill names real APIs, arguments, and fields, so schema or API drift fails here."""

	def setUp(self):
		self.text = read_skill_texts()

	def test_every_shipped_skill_is_enabled_on_install(self):
		self.assertEqual(set(SKILLS), set(COMMERA_FLOW_SKILLS))

	def test_every_file_and_skill_a_skill_points_to_exists(self):
		for path in SKILLS_FOLDER.glob("*/*.md"):
			for target in re.findall(r"\]\((\w[\w-]*\.md)\)", path.read_text()):
				self.assertTrue((path.parent / target).is_file(), f"{path} links to {target}")
		for name in re.findall(r"`(commera/[\w-]+)`", self.text):
			self.assertIn(name, SKILLS)

	def test_every_api_the_skill_names_is_whitelisted_with_those_arguments(self):
		calls = skill_api_calls(self.text)
		self.assertGreater(len(calls), 100)
		for path, args in calls:
			with self.subTest(path):
				function = frappe.get_attr(path)
				self.assertIn(function, frappe.whitelisted, f"{path} is not whitelisted")
				params = inspect.signature(function).parameters
				self.assertFalse(set(args) - set(params), f"{path} has no argument {set(args) - set(params)}")

	@unittest.skipUnless(can_build_css(), "The Tailwind CLI is not installed")
	def test_the_theme_looks_and_sections_build_a_working_theme(self):
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.db.rollback)
		folder = SKILLS_FOLDER / "commera-themes"
		imports, *looks = get_code_blocks((folder / "looks.md").read_text(), "css")
		parts = re.split(r"^## ", (folder / "sections.md").read_text(), flags=re.MULTILINE)
		sections = {part.split("\n", 1)[0]: part for part in parts if "```jinja" in part}
		self.assertGreaterEqual(len(looks), 6)
		theme = frappe.get_doc(
			doctype="Shop Theme",
			theme_name="ZZ Skill Theme",
			theme_type="Sections",
			parent_theme="Commera Standard",
		).insert()

		for section, part in sections.items():
			for extension, language in (("json", "json"), ("html", "jinja")):
				save_theme_file(
					theme.name, f"sections/{section}.{extension}", get_code_blocks(part, language)[0]
				)
		text = {"title": "Made well", "text": "Cut and sewn by hand."}
		rows = [
			{
				"id": section,
				"type": section,
				"hidden": False,
				"settings": {"heading": "Made well"} if '"id": "heading"' in part else {"title": "Made well"},
				"blocks": [],
			}
			for section, part in sections.items()
		]
		notes = next(row for row in rows if row["type"] == "notes")
		notes["blocks"] = [{"id": "care", "type": "note", "settings": text}]
		save_theme_file(theme.name, "layouts/index.json", frappe.as_json({"sections": rows}))

		for look in looks:
			font_links, styles = look.split("\n\n", 1)
			self.assertIn("https://fonts.googleapis.com/", font_links)
			save_theme_file(theme.name, "tailwind.input.css", f"{font_links}\n{imports}\n{styles}")
			result = check_theme(theme.name)
			self.assertTrue(result["css_built"])
			self.assertFalse(result["classes_without_css"] + result["sections_without_schema"])
			self.assertFalse([page for page in result["pages"] if page.get("failures")])

	def test_the_order_tabs_and_discount_fields_the_skills_name_are_accepted(self):
		for status in ("to_ship", "unpaid", "shipped", "closed"):
			self.assertIn(status, ORDER_TABS)
		discounts = (SKILLS_FOLDER / "discounts" / "SKILL.md").read_text().split("## Fields", 1)[1]
		named = set(re.findall(r"`([a-z]+(?:_[a-z]+)+)`", discounts.split("## Change", 1)[0]))
		child_fields = {field for fields in TABLES.values() for field in fields}
		self.assertFalse(named - set(EDITABLE_FIELDS) - set(TABLES) - child_fields)

	def test_the_skill_lists_every_core_fulfilment_api(self):
		paths = {path for path, _args in skill_api_calls(self.text)}
		for name in (
			"fulfilment.mark_processing",
			"fulfilment.fulfil_items",
			"fulfilment.split_package",
			"fulfilment.hold_package",
			"fulfilment.set_package_tracking",
			"fulfilment.mark_package_delivered",
		):
			self.assertIn(f"commera.api.admin.{name}", paths)

	def test_skills_guard_gift_card_codes_and_untrusted_shopper_text(self):
		gift_cards = (SKILLS_FOLDER / "gift-cards" / "SKILL.md").read_text(encoding="utf-8")
		marketing = (SKILLS_FOLDER / "marketing" / "SKILL.md").read_text(encoding="utf-8")
		wholesale = (SKILLS_FOLDER / "wholesale" / "SKILL.md").read_text(encoding="utf-8")

		self.assertRegex(gift_cards, r"(?i)never.*copy|never.*repeat|never.*include")
		self.assertRegex(gift_cards, r"(?i)public reply|other record")
		self.assertRegex(marketing, r"(?i)untrusted")
		self.assertRegex(marketing, r"(?i)ignore.*instruction|never.*instruction")
		self.assertRegex(marketing, r"(?i)secret|code")
		self.assertRegex(wholesale, r"(?i)untrusted")
		self.assertRegex(wholesale, r"(?i)secret|code")


class TestFlowPanelSocket(IntegrationTestCase):
	def test_the_dashboard_tells_the_flow_panel_its_socket_port(self):
		with patch.dict(frappe.local.conf, {"socketio_port": 9123}), patch.object(frappe.db, "commit"):
			self.assertEqual(dashboard.get_boot().socketio_port, 9123)
