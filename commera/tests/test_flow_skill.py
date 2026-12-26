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
from commera.api.admin.discounts import save_discount
from commera.api.admin.gift_cards import bulk_issue_gift_cards, issue_gift_card
from commera.gift_cards.bulk import CSV_CACHE_PREFIX, JOB_CACHE_PREFIX
from commera.migrate import enable_commera_flow_skill
from commera.plugins.custom import get_custom_plugins, has_studio_islands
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
SKILLS = ("commera/commera", "commera/commera-themes", "commera/custom-plugins")
API_CALL = re.compile(r"`(\w+)\.(\w+)\(([^`]*)\)`")
STANDARD_FIELDS = {"name", "creation", "modified", "owner", "docstatus", "idx"}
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
		for path in (
			"commera.api.admin.catalog.create_product",
			"commera.api.admin.catalog.set_variant_price",
			"commera.api.admin.orders.fulfil_order",
			*GIFT_CARD_WRITE_APIS,
		):
			self.assertTrue(call_api.requires_confirmation({"method": path}), path)

	def test_the_skill_documents_gift_card_guardrails_and_apis(self):
		skill_path = Path(frappe.get_app_path("commera")).parent / "skills" / "commera" / "SKILL.md"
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


def skill_api_calls(text: str) -> list[tuple[str, list[str]]]:
	"""Every `module.function(args)` the skill names, as a dotted path and its argument names."""
	return [
		(f"commera.api.admin.{module}.{function}", [arg.split("=")[0] for arg in split_top_level(args)])
		for module, function, args in API_CALL.findall(text)
	]


def skill_read_records_rows(text: str) -> list[tuple[str, list[str]]]:
	"""The DocType and fields of each row in the skill's `read_records` table."""
	section = text.split("With `read_records`:", 1)[1].split("## Write", 1)[0]
	rows = []
	for line in section.splitlines():
		cells = line.split("|")
		if len(cells) < 3 or "`" not in cells[2]:
			continue
		doctype = re.search(r"`([^`]+)`", cells[2]).group(1)
		filters, _sep, fields = cells[2].rpartition(":")
		filter_keys = re.findall(r'"(\w+)":', filters)
		rows.append((doctype, filter_keys + re.findall(r"`(\w+)`", fields)))
	return rows


class TestSkillMatchesTheCode(IntegrationTestCase):
	"""The skill names real APIs, arguments, and fields, so schema or API drift fails here."""

	def setUp(self):
		skill = Path(frappe.get_app_path("commera")).parent / "skills" / "commera" / "SKILL.md"
		self.text = skill.read_text()

	def test_every_api_the_skill_names_is_whitelisted_with_those_arguments(self):
		calls = skill_api_calls(self.text)
		self.assertGreater(len(calls), 30)
		for path, args in calls:
			with self.subTest(path):
				function = frappe.get_attr(path)
				self.assertIn(function, frappe.whitelisted, f"{path} is not whitelisted")
				params = inspect.signature(function).parameters
				self.assertFalse(set(args) - set(params), f"{path} has no argument {set(args) - set(params)}")

	def test_every_read_records_field_exists_on_its_doctype(self):
		rows = skill_read_records_rows(self.text)
		self.assertIn("Commera Collection", [doctype for doctype, _fields in rows])
		for doctype, fields in rows:
			with self.subTest(doctype):
				meta = frappe.get_meta(doctype)
				missing = [
					field for field in fields if field not in STANDARD_FIELDS and not meta.has_field(field)
				]
				self.assertFalse(missing, f"{doctype} has no field {missing}")

	def test_the_skill_lists_every_core_fulfilment_api(self):
		paths = {path for path, _args in skill_api_calls(self.text)}
		for name in (
			"orders.fulfil_order",
			"fulfilment.mark_processing",
			"fulfilment.fulfil_items",
			"fulfilment.split_package",
			"fulfilment.hold_package",
			"fulfilment.set_package_tracking",
			"fulfilment.mark_package_delivered",
		):
			self.assertIn(f"commera.api.admin.{name}", paths)


class TestFlowPanelSocket(IntegrationTestCase):
	def test_the_dashboard_tells_the_flow_panel_its_socket_port(self):
		with patch.dict(frappe.local.conf, {"socketio_port": 9123}), patch.object(frappe.db, "commit"):
			self.assertEqual(dashboard.get_boot().socketio_port, 9123)
