# Copyright (c) 2026, company@bwhstudios.com and Contributors

import importlib
import inspect
import json
import re
from pathlib import Path

import frappe
from frappe.tests import UnitTestCase

from commera.commands import commera_commands
from commera.platform.roles import COMMERA_ADMIN, COMMERA_USER
from commera.plugins.places import PLACES
from commera.plugins.user import PLUGINS_USER
from commera.scaffold import PLACE_KINDS
from commera.sdk import MODULES
from commera.sdk.events import HANDLER_HOOKS
from commera.storefront.plugins import SLOTS

COMMERA_ROOT = Path(frappe.get_app_source_path("commera"))
SKILLS_FOLDER = COMMERA_ROOT / "developer-skills"
PLUGIN_SKILL = SKILLS_FOLDER / "commera-plugin-dev"
SDK_CALL = re.compile(rf"\b({'|'.join(MODULES)})\.(\w+)\(([^()]*)\)")
CODE_SPAN = re.compile(r"`([^`\n]+)`")


def read_skill(folder: Path) -> str:
	return "\n".join(path.read_text() for path in sorted(folder.rglob("*.md")))


def get_table_keys(text: str, heading: str) -> set[str]:
	section = text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]
	rows = [line for line in section.splitlines() if line.startswith("|")]
	return set(CODE_SPAN.findall("\n".join(rows)))


class TestDeveloperSkills(UnitTestCase):
	def setUp(self):
		self.text = read_skill(PLUGIN_SKILL)
		self.backend = (PLUGIN_SKILL / "references" / "backend.md").read_text()

	def test_each_skill_is_named_after_its_folder_and_stays_out_of_flow(self):
		folders = [path.parent for path in SKILLS_FOLDER.glob("*/SKILL.md")]
		self.assertTrue(folders)
		for folder in folders:
			self.assertIn(f"\nname: {folder.name}\n", (folder / "SKILL.md").read_text())
			self.assertFalse((COMMERA_ROOT / "skills" / folder.name).exists())

	def test_every_file_the_skills_point_to_exists(self):
		for path in SKILLS_FOLDER.rglob("*.md"):
			for target in re.findall(r"\]\((?!https?:)([^)#]+)\)", path.read_text()):
				self.assertTrue((path.parent / target).exists(), f"{path} links to {target}")
		paths = re.findall(r"`apps/commera/([^`<]+)`", self.text)
		self.assertGreater(len(paths), 4)
		for path in paths:
			self.assertTrue((COMMERA_ROOT / path).exists(), path)

	def test_the_event_table_lists_every_event(self):
		self.assertEqual(get_table_keys(self.backend, "Events"), set(HANDLER_HOOKS["commera_events"]))

	def test_every_hook_is_described_and_every_hook_in_an_example_exists(self):
		for key in HANDLER_HOOKS["commera_hooks"]:
			self.assertIn(f"`{key}`", self.backend)
		for hook, body in re.findall(r"^(commera_events|commera_hooks) = \{(.*?)\}$", self.text, re.M | re.S):
			for key in re.findall(r'"(\w+)": \[', body):
				self.assertIn(key, HANDLER_HOOKS[hook])

	def test_the_storefront_table_lists_every_slot(self):
		storefront = (PLUGIN_SKILL / "references" / "storefront.md").read_text()
		self.assertEqual(set(re.findall(r"^\| `(\w+)` \|", storefront, re.M)), set(SLOTS))

	def test_the_store_page_gives_scripts_the_csrf_token_the_skill_reads(self):
		header = COMMERA_ROOT / "commera" / "templates" / "includes" / "commera-header-content.html"
		self.assertIn(
			'window.commera_storefront_config = {{ {\n\t\t"csrf_token": csrf_token,', header.read_text()
		)
		self.assertIn("window.commera_storefront_config?.csrf_token", self.text)

	def test_every_sdk_call_takes_the_arguments_the_skill_names(self):
		calls = [call for call in SDK_CALL.findall(self.text) if call[0] != "format" or call[1] == "money"]
		self.assertGreater(len(calls), 6)
		for module, function, arguments in calls:
			with self.subTest(f"{module}.{function}"):
				parameters = inspect.signature(
					getattr(importlib.import_module(f"commera.sdk.{module}"), function)
				).parameters
				keywords = re.findall(r"(\w+)=", arguments)
				names = [name.strip() for name in arguments.split(",") if re.fullmatch(r"\s*\w+\s*", name)]
				self.assertFalse(set(keywords) - set(parameters))
				if not keywords:
					self.assertLessEqual(len(names), len(parameters))

	def test_the_sdk_table_names_real_parameters(self):
		for module, function, arguments in SDK_CALL.findall("\n".join(get_table_keys(self.backend, "SDK"))):
			parameters = inspect.signature(
				getattr(importlib.import_module(f"commera.sdk.{module}"), function)
			).parameters
			for name in filter(None, (name.strip() for name in arguments.split(","))):
				self.assertIn(name, parameters, f"{module}.{function}")

	def test_every_dashboard_import_is_exported(self):
		api = (COMMERA_ROOT / "dashboard" / "src" / "plugin-api" / "index.js").read_text()
		exported = set(re.findall(r"\w+", " ".join(re.findall(r"export \{([^}]*)\}", api))))
		imports = re.findall(r"import \{([^}]*)\} from '@commera/admin'", self.text)
		self.assertTrue(imports)
		for names in imports:
			self.assertFalse({name.strip() for name in names.split(",")} - exported)

	def test_every_command_and_kind_exists(self):
		commands = set(re.findall(r"bench commera ([\w-]+)", self.text))
		self.assertTrue(commands)
		self.assertFalse(commands - set(commera_commands.commands))
		skill = (PLUGIN_SKILL / "SKILL.md").read_text()
		for kind in PLACE_KINDS:
			self.assertIn(f"`{kind}`", skill)

	def test_plugin_blocks_use_real_fields_and_icons(self):
		icons = json.loads((COMMERA_ROOT / "commera" / "sdk" / "plugin_icons.json").read_text())
		fields = {field for place in PLACES.values() for field in place["fields"]}
		blocks = re.findall(r"export const plugin = \{(.*?)\}", self.text, re.S)
		self.assertGreater(len(blocks), 2)
		for block in blocks:
			self.assertFalse(set(re.findall(r"(\w+): ", block)) - fields)
			for icon in re.findall(r"icon: '([^']+)'", block):
				self.assertIn(icon, icons)

	def test_the_roles_and_the_plugin_user_are_the_ones_commera_makes(self):
		for name in (COMMERA_ADMIN, COMMERA_USER, PLUGINS_USER):
			self.assertIn(f"`{name}`", self.backend)
