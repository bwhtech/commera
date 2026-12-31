#!/usr/bin/env python3
"""Unit tests for scripts/check_repo_rules.py."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts import check_repo_rules as rules


class TestCheckRepoRules(unittest.TestCase):
	def make_repo(self, files: dict[str, str]) -> Path:
		tmp = tempfile.TemporaryDirectory()
		self.addCleanup(tmp.cleanup)
		root = Path(tmp.name)
		for rel, content in files.items():
			path = root / rel
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_text(content)
		return root

	def test_blocks_tracked_plans_archives_and_pr_media(self):
		root = self.make_repo(
			{
				"docs/implementation/media/shot.png": "png",
				"docs/plans/roadmap.md": "# plan",
				"docs/feature-plan.md": "# plan",
				"archives/old.md": "# old",
				"mockups/checkout.html": "<html>",
				"docs/research/competitors.md": "# notes",
				"appearance.pdf": "%PDF",
				"docs/themes/localization.md": "# ok",
				"website/src/mockups.ts": "// ok",
			}
		)
		errors = rules.check_no_tracked_plans_or_pr_media(root)
		self.assertEqual(len(errors), 7)
		self.assertFalse(any("localization.md" in e for e in errors))

	def test_blocks_enqueue_reserved_kwarg_collision(self):
		root = self.make_repo(
			{
				"commera/bad.py": (
					"import frappe\n"
					"def fire(event, name):\n"
					"    pass\n"
					"def run():\n"
					"    frappe.enqueue(fire, event='order_paid', name='SO-1')\n"
				),
				"commera/good.py": (
					"import frappe\n"
					"def fire(event_name, name):\n"
					"    pass\n"
					"def run():\n"
					"    frappe.enqueue(fire, event_name='order_paid', name='SO-1', queue='short')\n"
				),
			}
		)
		errors = rules.check_python_rules(root)
		self.assertEqual(len(errors), 1)
		self.assertIn("python-enqueue-reserved-kwargs", errors[0])
		self.assertIn("commera/bad.py", errors[0])

	def test_blocks_portal_page_reading_session_user_without_no_cache(self):
		root = self.make_repo(
			{
				"commera/www/bad_page.py": (
					"import frappe\n"
					"def get_context(context):\n"
					"    if frappe.session.user == 'Guest':\n"
					"        return\n"
					"    context.no_cache = 1\n"
				),
				"commera/www/good_page.py": (
					"import frappe\n"
					"def get_context(context):\n"
					"    context.no_cache = 1\n"
					"    if frappe.session.user == 'Guest':\n"
					"        return\n"
				),
			}
		)
		errors = rules.check_python_rules(root)
		self.assertEqual(len(errors), 1)
		self.assertIn("python-portal-no-cache", errors[0])
		self.assertIn("bad_page.py", errors[0])

	def test_blocks_python_sql_loop_doc_json_guest_and_success_envelope(self):
		root = self.make_repo(
			{
				"commera/api/new_endpoint.py": (
					"import json\n"
					"import frappe\n"
					"@frappe.whitelist(allow_guest=True)\n"
					"def do_stuff(payload, names):\n"
					"    data = json.loads(payload)\n"
					"    frappe.db.sql('select 1')\n"
					"    for n in names:\n"
					"        frappe.get_doc('Item', n)\n"
					"    return {'success': True, 'data': data}\n"
				),
			}
		)
		errors = rules.check_python_rules(root)
		tags = {e.split("]")[0].lstrip("[") for e in errors}
		self.assertEqual(
			tags,
			{
				"python-no-raw-sql",
				"python-no-get-doc-in-loop",
				"python-no-json-loads",
				"python-guest-rate-limit",
				"python-no-success-envelope",
			},
		)

	def test_custom_fields_require_explicit_declarations_and_string_names(self):
		cases = (
			("CUSTOM_FIELDS = {'Item': [dict(fieldname='custom_notes')]}", "dict literal"),
			("CUSTOM_FIELDS: dict = {'Item': [{'fieldname': 'custom_notes'}]}", "custom_notes"),
			("CUSTOM_FIELDS = {'Item': fields}", "dict literal"),
			("from shared import fields as CUSTOM_FIELDS", "dict literal"),
			("CUSTOM_FIELDS = {'Item': [{'fieldname': None}]}", "literal string fieldname"),
		)
		declaration = "from shared import ITEM_FIELDS\nCUSTOM_FIELDS = {'Item': []}\n"
		cases += tuple(
			(declaration + mutation, "Keep CUSTOM_FIELDS in its declaration")
			for mutation in (
				"CUSTOM_FIELDS['Item'].extend(ITEM_FIELDS)",
				"CUSTOM_FIELDS['Item'].append(ITEM_FIELDS[0])",
				"CUSTOM_FIELDS['Item'] += ITEM_FIELDS",
				"CUSTOM_FIELDS['Item'] = ITEM_FIELDS",
				"CUSTOM_FIELDS.update(Item=ITEM_FIELDS)",
				"fields = CUSTOM_FIELDS['Item']; fields.extend(ITEM_FIELDS)",
			)
		)
		for source, message in cases:
			with self.subTest(source=source):
				root = self.make_repo({"commera/setup/customizations.py": source})
				errors = rules.check_python_rules(root)
				self.assertEqual(len(errors), 1)
				self.assertIn(message, errors[0])

	def test_custom_field_baseline_applies_only_to_the_original_doctype(self):
		root = self.make_repo(
			{
				"commera/shipping/customizations.py": (
					"CUSTOM_FIELDS = {('Shipment', 'Item'): [{'fieldname': 'custom_cod'},"
					" {'fieldname': 'commera_tracking_note'}]}"
				)
			}
		)
		errors = rules.check_python_rules(root)
		self.assertEqual(len(errors), 1)
		self.assertIn("'custom_cod' on 'Item'", errors[0])

	def test_custom_field_fixture_records_need_the_commera_prefix(self):
		records = [
			{"doctype": "Custom Field", "dt": "Shipment", "fieldname": "custom_cod"},
			{"doctype": "Custom Field", "dt": "Shipment", "fieldname": "commera_tracking_note"},
			{"doctype": "Property Setter", "doc_type": "Shipment", "field_name": "custom_cod"},
		]
		root = self.make_repo({"commera/fixtures/mixed.json": json.dumps(records)})
		errors = rules.run_all_checks(root)
		self.assertEqual(len(errors), 1)
		self.assertIn("'custom_cod' on 'Shipment'", errors[0])

	def test_registered_module_custom_exports_require_the_commera_prefix(self):
		root = self.make_repo(
			{
				"commera/modules.txt": "Commera\n",
				"commera/commera/custom/item.json": json.dumps(
					{
						"doctype": "Item",
						"sync_on_migrate": 1,
						"custom_fields": [
							{"dt": "Item", "fieldname": "custom_notes"},
							{"dt": "Item", "fieldname": "commera_notes"},
						],
					}
				),
			}
		)
		errors = rules.check_custom_field_fixtures(root)
		self.assertEqual(len(errors), 1)
		self.assertIn("'custom_notes' on 'Item'", errors[0])

	def test_ignores_nested_fixtures_and_unregistered_module_custom_exports(self):
		field = {"doctype": "Custom Field", "dt": "Item", "fieldname": "custom_notes"}
		root = self.make_repo(
			{
				"commera/modules.txt": "Commera\n",
				"commera/commera/fixtures/item.json": json.dumps([field]),
				"commera/example/custom/item.json": json.dumps(
					{"doctype": "Item", "sync_on_migrate": 1, "custom_fields": [field]}
				),
			}
		)
		self.assertEqual(rules.check_custom_field_fixtures(root), [])

	def test_blocks_dashboard_api_styling_i18n_todo_settings_and_plugin_api(self):
		root = self.make_repo(
			{
				"dashboard/src/pages/Bad.vue": (
					"<script setup>\n"
					"import { useCall } from 'frappe-ui'\n"
					"// TODO: clean up\n"
					"const x = fetch('/api/method/foo')\n"
					"const cls = `text-${color}`\n"
					"const msg = __(`Hello ${name}`)\n"
					"const clean = err.replace(/^Error:\\s*/, '')\n"
					"</script>\n"
					"<template>\n"
					'  <div style="color: red" class="ml-4 text-[#123456]">Hi</div>\n'
					"</template>\n"
				),
				"dashboard/src/components/settings/BadSettings.vue": (
					'<template><Button label="Save" /></template>\n'
				),
				"dashboard/src/ia/badStore.js": "import { useAdminRead } from '../data/api'\n",
				"dashboard/src/data/BadView.vue": "<template><div /></template>\n",
				"dashboard/src/plugin-api/index.js": "export { default as AppPageHeader } from '../components/AppPageHeader.vue'\n",
			}
		)
		errors = rules.check_dashboard_rules(root)
		tags = {e.split("]")[0].lstrip("[") for e in errors}
		self.assertTrue(
			{
				"dashboard-api-door",
				"dashboard-error-stripping",
				"dashboard-settings-autosave",
				"dashboard-directory-boundaries",
				"dashboard-styling-tokens",
				"dashboard-no-bare-todo",
				"dashboard-plugin-api-chrome",
				"dashboard-i18n-literal",
				"dashboard-logical-rtl",
			}.issubset(tags),
			f"Missing expected tags; got {tags}",
		)

	def test_blocks_dashboard_lockfile_drift(self):
		root = self.make_repo(
			{
				"dashboard/package.json": json.dumps({"dependencies": {"vue": "^3.5.0", "zod": "^3.0.0"}}),
				"dashboard/package-lock.json": json.dumps(
					{"packages": {"": {"dependencies": {"vue": "^3.5.0"}}}}
				),
				"dashboard/yarn.lock": '"vue@^3.5.0":\n  version "3.5.0"\n',
			}
		)
		errors = rules.check_dashboard_lockfiles(root)
		self.assertEqual(len(errors), 2)
		self.assertTrue(all("zod" in e for e in errors))

	def test_blocks_ablation_failure_modes_rating_readonly_dynamic_style_and_missing_ar(self):
		root = self.make_repo(
			{
				"commera/translations/ar.csv": "Known string,نص معروف\n",
				"dashboard/src/components/BadCard.vue": (
					"<template>\n"
					'  <Rating :model-value="4" readonly />\n'
					"  <div :style=\"{ width: pct + '%' }\" />\n"
					"  <span>{{ __('Brand new label') }}</span>\n"
					"</template>\n"
				),
			}
		)
		errors = rules.check_dashboard_rules(root)
		tags = {e.split("]")[0].lstrip("[") for e in errors}
		self.assertEqual(
			tags,
			{
				"dashboard-rating-no-readonly",
				"dashboard-no-dynamic-style",
				"dashboard-ar-translations",
			},
		)

	def test_blocks_upward_api_and_www_imports_from_domain_modules(self):
		root = self.make_repo(
			{
				"commera/orders/bad.py": "from commera.api.storefront.browser_checkout import place_order\n",
				"commera/sdk/bad_www.py": "from commera.www.cart.checkout import cart_needs_refresh\n",
				"commera/api/good.py": "from commera.api.storefront.orders import cancel_order\n",
				"commera/www/good.py": "from commera.api.storefront.browser_cart import update_variant\n",
				"commera/themes/starter/pages/index.py": "from commera.www.index import set_home_seo\n",
			}
		)
		errors = rules.check_python_rules(root)
		self.assertEqual(len(errors), 2)
		self.assertTrue(all("python-no-upward-api-import" in e for e in errors))
		self.assertTrue(any("commera/orders/bad.py" in e for e in errors))
		self.assertTrue(any("commera/sdk/bad_www.py" in e for e in errors))

	def test_blocks_new_modules_at_the_app_root(self):
		root = self.make_repo(
			{"commera/hooks.py": "", "commera/helpers.py": "", "commera/catalog/helpers.py": ""}
		)
		errors = rules.check_root_modules(root)
		self.assertEqual(len(errors), 1)
		self.assertIn("commera/helpers.py: [python-no-root-module]", errors[0])

	def test_blocks_new_modules_at_the_api_root(self):
		root = self.make_repo(
			{"commera/api/mobile.py": "", "commera/api/cart.py": "", "commera/api/storefront/cart.py": ""}
		)
		errors = rules.check_api_root_modules(root)
		self.assertEqual(len(errors), 1)
		self.assertIn("commera/api/cart.py: [python-no-api-root-module]", errors[0])

	def test_blocks_raw_frappe_ui_call_cached_resource_and_ia_product_actions(self):
		root = self.make_repo(
			{
				"dashboard/src/components/BadActivity.vue": (
					"<script setup>\nimport { Button, call, getCachedResource } from 'frappe-ui'\n</script>\n"
				),
				"dashboard/src/ia/productActions.js": ("import { useAdminAction } from '../data/api'\n"),
			}
		)
		errors = rules.check_dashboard_rules(root)
		self.assertTrue(any("dashboard-api-door" in e and "BadActivity.vue" in e for e in errors))
		self.assertTrue(
			any("dashboard-directory-boundaries" in e and "productActions.js" in e for e in errors)
		)


if __name__ == "__main__":
	unittest.main()
