#!/usr/bin/env python3
"""Enforce Commera Python, dashboard, and repo-hygiene rules mechanically."""

from __future__ import annotations

import ast
import csv
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

# Legacy per-file ceilings — lower as cleanup lands, never raise.

PYTHON_RAW_SQL_BASELINE: dict[str, int] = {
	"commera/api/storefront/analytics.py": 1,
	"commera/commera/doctype/product_review/product_review.py": 3,
	"commera/platform/db.py": 3,
	"commera/checkout/item_price_guard.py": 1,
}

PYTHON_GET_DOC_IN_LOOP_BASELINE: dict[str, int] = {
	"commera/api/admin/imports.py": 2,
	"commera/api/admin/inventory.py": 1,
	"commera/api/admin/sample_products.py": 1,
	"commera/builder_themes/editor.py": 1,
	"commera/commera/doctype/commera_menu/commera_menu.py": 1,
	"commera/commera/doctype/commera_settings/navbar/navbar_manager.py": 1,
	"commera/customers/party.py": 1,
	"commera/discounts/usage.py": 1,
	"commera/setup/demo/fashion.py": 1,
	"commera/catalog/collection_products.py": 1,
	"commera/catalog/store_options.py": 1,
	"commera/events/webhooks.py": 1,
	"commera/www/account/orders/index.py": 1,
}

PYTHON_JSON_LOADS_BASELINE: dict[str, int] = {
	"commera/analytics/events.py": 1,
	"commera/builder_themes/agent_tools.py": 1,
	"commera/builder_themes/block_walk.py": 1,
	"commera/localization/resources.py": 1,
	"commera/localization/translation_items.py": 2,
	"commera/plugins/places.py": 2,
}

PYTHON_GUEST_NO_RATE_LIMIT_BASELINE: dict[str, int] = {
	"commera/api/storefront/browser_cart.py": 1,
	"commera/api/storefront/reviews.py": 1,
	"commera/localization/boot_translations.py": 1,
}

PYTHON_SUCCESS_ENVELOPE_BASELINE: dict[str, int] = {
	"commera/api/storefront/browser_cart.py": 1,
}

PYTHON_UPWARD_API_IMPORT_BASELINE: dict[str, int] = {}

# Frappe loads these from the app root. Every other module belongs to a domain package.
ROOT_MODULES = frozenset({"__init__.py", "commands.py", "hooks.py", "uninstall.py"})
# Neither shopper nor staff endpoints: the mobile app's store lookup and the page that accepts an invite.
API_ROOT_MODULES = frozenset({"mobile.py", "store_invite.py"})

DASHBOARD_FETCH_ALLOWLIST: set[str] = {
	"dashboard/src/data/api.js",
	"dashboard/src/data/categorySearch.js",
	"dashboard/src/data/devBoot.js",
	"dashboard/src/utils/embeddedFontCss.js",
}

DASHBOARD_IA_FETCH_ALLOWLIST: set[str] = set()

DASHBOARD_PHYSICAL_RTL_BASELINE: dict[str, int] = {
	"dashboard/src/components/settings/AppSettingsDialog.vue": 2,
	"dashboard/src/pages/Collections.vue": 1,
	"dashboard/src/pages/Customers.vue": 1,
	"dashboard/src/pages/Products.vue": 1,
}

DASHBOARD_DYNAMIC_STYLE_BASELINE: dict[str, int] = {
	"dashboard/src/components/ColorPicker.vue": 3,
	"dashboard/src/components/ProductPlaceholder.vue": 1,
	"dashboard/src/components/SwatchDot.vue": 1,
	"dashboard/src/components/settings/CustomerEmailDetail.vue": 1,
	"dashboard/src/components/settings/SettingsFieldControl.vue": 1,
	"dashboard/src/components/storefront/ChromePreview.vue": 2,
	"dashboard/src/components/storefront/LayoutPreviewCanvas.vue": 2,
	"dashboard/src/components/storefront/NavigationEditor.vue": 1,
}

DASHBOARD_MISSING_AR_BASELINE: dict[str, int] = {
	"dashboard/src/components/order/TrackingDialog.vue": 1,
	"dashboard/src/components/settings/LanguagesSettings.vue": 1,
	"dashboard/src/components/translations/TranslationImportDialog.vue": 1,
}

# Custom fields grandfathered on their original DocTypes.
CUSTOM_FIELD_GENERIC_NAME_BASELINE: dict[str, frozenset[tuple[str, str]]] = {
	"commera/commera/customizations.py": frozenset(
		{
			("Address", "custom_store_location"),
			("Delivery Note", "custom_code_order_discount"),
			("Delivery Note", "custom_commera_fulfilment_col"),
			("Delivery Note", "custom_commera_fulfilment_section"),
			("Delivery Note", "custom_delivered_at"),
			("Delivery Note", "custom_discount_allocations"),
			("Delivery Note", "custom_fulfilled_at"),
			("Delivery Note", "custom_fulfilment_on_hold"),
			("Delivery Note", "custom_fulfilment_status"),
			("Delivery Note", "custom_held_at"),
			("Delivery Note", "custom_hold_note"),
			("Delivery Note", "custom_hold_reason"),
			("Delivery Note", "custom_label_printed_at"),
			("Delivery Note", "custom_tracking_carrier"),
			("Delivery Note", "custom_tracking_number"),
			("Delivery Note", "custom_tracking_url"),
			("Delivery Note Item", "custom_code_discount"),
			("Delivery Note Item", "custom_discount"),
			("Delivery Note Item", "custom_reason_for_return"),
			("Delivery Note Item", "custom_return_remarks"),
			("Item", "custom_collections"),
			("Item", "custom_ecommerce_tab"),
			("Item", "custom_ecommerce_variant_grid"),
			("Item", "custom_is_sample_product"),
			("Item", "custom_package_height"),
			("Item", "custom_package_length"),
			("Item", "custom_package_width"),
			("Item Group", "custom_displayname"),
			("Quotation", "custom_analytics_session_id"),
			("Quotation", "custom_cart_attributes"),
			("Quotation", "custom_cart_details_section"),
			("Quotation", "custom_code_order_discount"),
			("Quotation", "custom_delivery_charge"),
			("Quotation", "custom_delivery_option"),
			("Quotation", "custom_discount_allocations"),
			("Quotation", "custom_discount_codes"),
			("Quotation", "custom_discounts_column_break"),
			("Quotation", "custom_discounts_section"),
			("Quotation", "custom_ecommerce_tab"),
			("Quotation", "custom_fulfilment_column_break"),
			("Quotation", "custom_fulfilment_section"),
			("Quotation", "custom_guest_cart_key"),
			("Quotation", "custom_is_store_pickup"),
			("Quotation", "custom_reviewed_checkout"),
			("Quotation", "custom_reviewed_total"),
			("Quotation", "custom_shipping_discount"),
			("Quotation", "custom_shipping_discount_id"),
			("Quotation", "custom_shipping_provider"),
			("Quotation", "custom_shipping_service_code"),
			("Quotation", "custom_store"),
			("Quotation", "custom_tracking_column_break"),
			("Quotation", "custom_tracking_section"),
			("Quotation", "custom_utm_campaign"),
			("Quotation", "custom_utm_medium"),
			("Quotation", "custom_utm_source"),
			("Quotation Item", "custom_code_discount"),
			("Quotation Item", "custom_discount"),
			("Quotation Item", "custom_line_attributes"),
			("Sales Invoice", "custom_cart_attributes"),
			("Sales Invoice", "custom_cart_details_section"),
			("Sales Invoice", "custom_code_order_discount"),
			("Sales Invoice", "custom_discount_allocations"),
			("Sales Invoice", "custom_discount_codes"),
			("Sales Invoice", "custom_discounts_column_break"),
			("Sales Invoice", "custom_discounts_section"),
			("Sales Invoice", "custom_ecommerce_tab"),
			("Sales Invoice", "custom_shipping_discount"),
			("Sales Invoice", "custom_shipping_discount_id"),
			("Sales Invoice Item", "custom_code_discount"),
			("Sales Invoice Item", "custom_discount"),
			("Sales Invoice Item", "custom_line_attributes"),
			("Sales Order", "custom_analytics_session_id"),
			("Sales Order", "custom_cart_attributes"),
			("Sales Order", "custom_cart_details_section"),
			("Sales Order", "custom_code_order_discount"),
			("Sales Order", "custom_delivery_charge"),
			("Sales Order", "custom_delivery_option"),
			("Sales Order", "custom_discount_allocations"),
			("Sales Order", "custom_discount_codes"),
			("Sales Order", "custom_discounts_column_break"),
			("Sales Order", "custom_discounts_section"),
			("Sales Order", "custom_ecommerce_payment_mode"),
			("Sales Order", "custom_ecommerce_status"),
			("Sales Order", "custom_ecommerce_tab"),
			("Sales Order", "custom_fulfilment_column_break"),
			("Sales Order", "custom_fulfilment_section"),
			("Sales Order", "custom_is_store_pickup"),
			("Sales Order", "custom_order_access_key"),
			("Sales Order", "custom_order_access_key_issued_on"),
			("Sales Order", "custom_payment_section"),
			("Sales Order", "custom_shipping_discount"),
			("Sales Order", "custom_shipping_discount_id"),
			("Sales Order", "custom_shipping_provider"),
			("Sales Order", "custom_shipping_service_code"),
			("Sales Order", "custom_store"),
			("Sales Order", "custom_tracking_column_break"),
			("Sales Order", "custom_tracking_section"),
			("Sales Order", "custom_utm_campaign"),
			("Sales Order", "custom_utm_medium"),
			("Sales Order", "custom_utm_source"),
			("Sales Order Item", "custom_code_discount"),
			("Sales Order Item", "custom_discount"),
			("Sales Order Item", "custom_line_attributes"),
			("Warehouse", "custom_store_pickup"),
		}
	),
	"commera/shipping/customizations.py": frozenset(
		{
			("Shipment", "custom_booking_column"),
			("Shipment", "custom_booking_section"),
			("Shipment", "custom_cod"),
			("Shipment", "custom_cod_amount"),
			("Shipment", "custom_commera_column"),
			("Shipment", "custom_commera_section"),
			("Shipment", "custom_cost_currency"),
			("Shipment", "custom_currency"),
			("Shipment", "custom_label_url"),
			("Shipment", "custom_last_webhook_event_id"),
			("Shipment", "custom_manifest_url"),
			("Shipment", "custom_order_ref"),
			("Shipment", "custom_pickup_ref"),
			("Shipment", "custom_provider_status"),
			("Shipment", "custom_sales_order"),
			("Shipment", "custom_service_code"),
			("Shipment", "custom_shipment_status"),
			("Shipment", "custom_shipping_provider"),
			("Shipment", "custom_shipping_service"),
			("Shipment", "custom_status_before_hold"),
			("Shipment", "custom_tracking_events"),
			("Shipment", "custom_tracking_ref"),
			("Shipment", "custom_tracking_section"),
			("Shipping Rule Condition", "free_shipping"),
			("Shipping Rule Condition", "shipping_service"),
		}
	),
}

ENQUEUE_RESERVED_KWARGS: frozenset[str] = frozenset(
	{"event", "queue", "timeout", "job_name", "now", "at_front", "enqueue_after_commit"}
)

PLUGIN_API_FORBIDDEN_EXPORTS: frozenset[str] = frozenset(
	{
		"AppPageHeader",
		"PageBody",
		"PluginPageFrame",
		"PluginCardFrame",
		"PluginActionDialog",
		"PluginSettingsPanel",
	}
)

# Dashboard and repo-hygiene matchers.

FORBIDDEN_DASHBOARD_API = re.compile(
	r"\b(frappe\.call|useCall|createResource|createListResource|createDocumentResource|getCachedResource|useList|useDoc)\b"
)
FRAPPE_UI_RAW_CALL_IMPORT = re.compile(r"""import\s*\{[^}]*\b(call)\b[^}]*\}\s*from\s*['"]frappe-ui['"]""")
RAW_FETCH_CALL = re.compile(r"(?<![.\w$])fetch\s*\(")
ERROR_STRIP_RE = re.compile(r"Error:\\s\*|replace\([^\n]*Error:")
SAVE_BUTTON_RE = re.compile(r"""(?:label\s*=\s*["']Save["']|:label\s*=\s*["'][^"']*__\(['"]Save['"]\))""")
STATIC_STYLE_ATTR_RE = re.compile(r"""(?<![:\w-])style\s*=\s*["']""")
TEMPLATE_HEX_COLOR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
PLACEHOLDER_HEX_RE = re.compile(r"""placeholder\s*=\s*["']#[0-9a-fA-F]{3,8}["']""")
DYNAMIC_TAILWIND_RE = re.compile(
	r"`[^`]*\b(?:text|bg|border|p|px|py|ps|pe|m|mx|my|ms|me|w|h|gap|rounded|grid-cols)-\$\{"
	r"""|['"](?:text|bg|border|p|m|w|h|gap|rounded)-['"]\s*\+"""
)
PHYSICAL_RTL_CLASS_RE = re.compile(
	r"\b(?:ml|mr|pl|pr|text-left|text-right|rounded-l|rounded-r|border-l|border-r)(?:-[^\s\"'`>]+|\b)"
)
BARE_TODO_RE = re.compile(r"(?://|<!--)[^\n]*\bTODO\b")
NON_LITERAL_I18N_RE = re.compile(r"""(?<![\w$])__\(\s*(?:`[^`]*`|['"][^'"]*['"]\s*\+)""")
LITERAL_I18N_RE = re.compile(r"""(?<![\w$])__\(\s*(['"])((?:\\.|(?!\1).)+?)\1""")
DYNAMIC_STYLE_BIND_RE = re.compile(r":style\s*=")
RATING_TAG_RE = re.compile(r"<Rating\b[^>]*>", re.S)
IA_FETCH_RE = re.compile(
	r"""from\s+['"][^'"]*data/api|useAdminRead|useAdminAction|useMethodRead|useMethodAction|(?<![.\w$])fetch\s*\("""
)
UTILS_APP_IMPORT_RE = re.compile(r"""from\s+['"][^'"]*(?:pages/|components/)""")
BLOCKED_TRACKED_PATH_RE = re.compile(
	r"^(?:docs/implementation/media/|docs/plans/|docs/research/|plans/|archives?/|mockups/|.*[-_]plan\.md$|[^/]+\.(?:pdf|png|jpe?g|gif|mp4)$)"
)


def rel_path(root: Path, path: Path) -> str:
	return path.relative_to(root).as_posix()


def is_test_python_file(rel: str) -> bool:
	parts = Path(rel).parts
	name = Path(rel).name
	return (
		"tests" in parts
		or "patches" in parts
		or "scaffold" in parts
		or name.startswith("test_")
		or name.endswith("_tests.py")
	)


def check_ratchet(
	rule_name: str,
	counts: Counter[str],
	baseline: dict[str, int],
	locations: dict[str, list[int]],
	hint: str,
) -> list[str]:
	errors = []
	for path, count in sorted(counts.items()):
		allowed = baseline.get(path, 0)
		if count > allowed:
			lines = ", ".join(str(n) for n in locations[path])
			errors.append(f"[{rule_name}] {path} (lines {lines}): {count} found (baseline {allowed}). {hint}")
	return errors


def check_python_rules(root: Path) -> list[str]:
	errors: list[str] = []
	raw_sql_counts: Counter[str] = Counter()
	raw_sql_lines: dict[str, list[int]] = {}
	loop_doc_counts: Counter[str] = Counter()
	loop_doc_lines: dict[str, list[int]] = {}
	json_loads_counts: Counter[str] = Counter()
	json_loads_lines: dict[str, list[int]] = {}
	guest_rl_counts: Counter[str] = Counter()
	guest_rl_lines: dict[str, list[int]] = {}
	success_env_counts: Counter[str] = Counter()
	success_env_lines: dict[str, list[int]] = {}
	upward_api_counts: Counter[str] = Counter()
	upward_api_lines: dict[str, list[int]] = {}

	commera_dir = root / "commera"
	if not commera_dir.is_dir():
		return errors

	for path in sorted(commera_dir.rglob("*.py")):
		rel = rel_path(root, path)
		if is_test_python_file(rel):
			continue
		source = path.read_text(errors="ignore")
		try:
			tree = ast.parse(source, filename=rel)
		except SyntaxError as err:
			errors.append(f"[python-syntax-error] {rel}:{err.lineno}: {err.msg}")
			continue

		# Collect local function signatures for frappe.enqueue reserved-kwarg checking
		func_params: dict[str, set[str]] = {}
		for node in tree.body:
			if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
				args = node.args
				names = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
				func_params[node.name] = names

		for node in ast.walk(tree):
			if isinstance(node, ast.Call):
				fn = ast.unparse(node.func)
				if fn == "frappe.db.sql":
					raw_sql_counts[rel] += 1
					raw_sql_lines.setdefault(rel, []).append(node.lineno)
				elif fn == "json.loads":
					json_loads_counts[rel] += 1
					json_loads_lines.setdefault(rel, []).append(node.lineno)
				elif fn == "frappe.enqueue":
					errors.extend(check_enqueue_call(rel, node, func_params))

			if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
				decs = [ast.unparse(d) for d in node.decorator_list]
				is_guest = any("whitelist" in d and "allow_guest=True" in d for d in decs)
				has_rl = any("rate_limit(" in d for d in decs)
				if is_guest and not has_rl:
					guest_rl_counts[rel] += 1
					guest_rl_lines.setdefault(rel, []).append(node.lineno)

			if (
				rel.startswith("commera/api/")
				and isinstance(node, ast.Return)
				and isinstance(node.value, ast.Dict)
			):
				keys = [k.value for k in node.value.keys if isinstance(k, ast.Constant)]
				if "success" in keys:
					success_env_counts[rel] += 1
					success_env_lines.setdefault(rel, []).append(node.lineno)

		walk_loop_get_doc(tree, rel, loop_doc_counts, loop_doc_lines)
		if not rel.startswith(("commera/api/", "commera/www/", "commera/themes/")):
			walk_upward_api_imports(tree, rel, upward_api_counts, upward_api_lines)

		if rel.startswith("commera/www/"):
			errors.extend(check_portal_no_cache(rel, tree, source))

		errors.extend(check_custom_field_prefix(rel, tree))

	errors.extend(
		check_ratchet(
			"python-no-raw-sql",
			raw_sql_counts,
			PYTHON_RAW_SQL_BASELINE,
			raw_sql_lines,
			"Use frappe.qb, frappe.get_all, or frappe.db.get_value instead of frappe.db.sql.",
		)
	)
	errors.extend(
		check_ratchet(
			"python-no-get-doc-in-loop",
			loop_doc_counts,
			PYTHON_GET_DOC_IN_LOOP_BASELINE,
			loop_doc_lines,
			"Fetch rows once with frappe.get_all before the loop instead of frappe.get_doc/get_cached_doc inside it.",
		)
	)
	errors.extend(
		check_ratchet(
			"python-no-json-loads",
			json_loads_counts,
			PYTHON_JSON_LOADS_BASELINE,
			json_loads_lines,
			"Use frappe.parse_json instead of json.loads.",
		)
	)
	errors.extend(
		check_ratchet(
			"python-guest-rate-limit",
			guest_rl_counts,
			PYTHON_GUEST_NO_RATE_LIMIT_BASELINE,
			guest_rl_lines,
			"Every @frappe.whitelist(allow_guest=True) endpoint must carry @rate_limit.",
		)
	)
	errors.extend(
		check_ratchet(
			"python-no-success-envelope",
			success_env_counts,
			PYTHON_SUCCESS_ENVELOPE_BASELINE,
			success_env_lines,
			"Return data directly and throw on error instead of {'success': True} envelopes.",
		)
	)
	errors.extend(
		check_ratchet(
			"python-no-upward-api-import",
			upward_api_counts,
			PYTHON_UPWARD_API_IMPORT_BASELINE,
			upward_api_lines,
			"Domain and SDK modules must not import from commera.api.* or commera.www.*; move shared logic downward.",
		)
	)
	return errors


def walk_upward_api_imports(
	tree: ast.AST,
	rel: str,
	counts: Counter[str],
	locations: dict[str, list[int]],
) -> None:
	for node in ast.walk(tree):
		if isinstance(node, ast.ImportFrom) and node.module:
			if node.module == "commera.api" or node.module.startswith(("commera.api.", "commera.www.")):
				counts[rel] += 1
				locations.setdefault(rel, []).append(node.lineno)
		elif isinstance(node, ast.Import):
			for alias in node.names:
				if alias.name == "commera.api" or alias.name.startswith(("commera.api.", "commera.www.")):
					counts[rel] += 1
					locations.setdefault(rel, []).append(node.lineno)


def check_root_modules(root: Path) -> list[str]:
	message = "[python-no-root-module] Put the module in the package of its domain (AGENTS.md lists them)."
	return [
		f"commera/{path.name}: {message}"
		for path in sorted((root / "commera").glob("*.py"))
		if path.name not in ROOT_MODULES
	]


def check_api_root_modules(root: Path) -> list[str]:
	message = "[python-no-api-root-module] Put shopper endpoints in api/storefront, and staff endpoints in api/admin."
	return [
		f"commera/api/{path.name}: {message}"
		for path in sorted((root / "commera/api").glob("*.py"))
		if path.name not in API_ROOT_MODULES
	]


def check_custom_field_prefix(rel: str, tree: ast.Module) -> list[str]:
	allowed = CUSTOM_FIELD_GENERIC_NAME_BASELINE.get(rel, frozenset())
	declarations = [
		node
		for node in tree.body
		if isinstance(node, ast.Assign | ast.AnnAssign)
		and any(
			isinstance(target, ast.Name) and target.id == "CUSTOM_FIELDS"
			for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
		)
	]
	bindings = [
		node
		for node in ast.walk(tree)
		if (isinstance(node, ast.Name) and node.id == "CUSTOM_FIELDS" and isinstance(node.ctx, ast.Store))
		or (isinstance(node, ast.alias) and (node.asname or node.name) == "CUSTOM_FIELDS")
	]
	installer_reads = set()
	if rel == "commera/setup/customizations.py":
		installer_reads = {
			node.args[0]
			for node in ast.walk(tree)
			if isinstance(node, ast.Call)
			and ast.unparse(node)
			in {"create_custom_fields(module.CUSTOM_FIELDS)", "get_fields_by_doctype(module.CUSTOM_FIELDS)"}
		}
	for node in ast.walk(tree):
		if (
			(
				isinstance(node, ast.Name)
				and node.id == "CUSTOM_FIELDS"
				and not isinstance(node.ctx, ast.Store)
			)
			or (isinstance(node, ast.Attribute) and node.attr == "CUSTOM_FIELDS")
		) and node not in installer_reads:
			return [
				f"[custom-field-commera-prefix] {rel}: Keep CUSTOM_FIELDS in its declaration (line {node.lineno})."
			]

	if not bindings and rel not in CUSTOM_FIELD_GENERIC_NAME_BASELINE:
		return []

	format_error = (
		f"[custom-field-commera-prefix] {rel}: Declare CUSTOM_FIELDS once as a module-level dict literal "
		"with literal DocType keys (strings or tuples of strings), lists of dict literals, "
		"and explicit string keys in each field dict."
	)
	if len(declarations) != 1 or len(bindings) != 1:
		return [format_error]
	declaration = declarations[0]
	if not isinstance(declaration.value, ast.Dict) or (
		isinstance(declaration, ast.Assign) and len(declaration.targets) != 1
	):
		return [format_error]

	errors = []
	mapping = declarations[0].value
	for key, group in zip(mapping.keys, mapping.values, strict=True):
		doctypes = key.elts if isinstance(key, ast.Tuple) else [key]
		if not doctypes or not all(
			isinstance(dt, ast.Constant) and isinstance(dt.value, str) for dt in doctypes
		):
			return [format_error]
		if not isinstance(group, ast.List):
			return [format_error]
		for field in group.elts:
			if not isinstance(field, ast.Dict) or not all(
				isinstance(key, ast.Constant) and isinstance(key.value, str) for key in field.keys
			):
				return [format_error]
			properties = {key.value: value for key, value in zip(field.keys, field.values, strict=True)}
			name_node = properties.get("fieldname")
			name = name_node.value if isinstance(name_node, ast.Constant) else None
			location = f"{rel} (line {(name_node or field).lineno})"
			for doctype in doctypes:
				error = custom_field_name_error(location, doctype.value, name, allowed)
				if error:
					errors.append(error)
	return errors


def custom_field_name_error(
	location: str, doctype: object, name: object, allowed: frozenset[tuple[str, str]]
) -> str | None:
	prefix = f"[custom-field-commera-prefix] {location}:"
	if not isinstance(name, str):
		return f"{prefix} Custom Field on {doctype!r} needs a literal string fieldname."
	if not isinstance(doctype, str) or not doctype:
		return f"{prefix} Custom Field {name!r} needs a literal DocType name."
	if not name.startswith("commera_") and (doctype, name) not in allowed:
		return f"{prefix} Name the Custom Field {name!r} on {doctype!r} with the `commera_` prefix."
	return None


def check_custom_field_fixtures(root: Path) -> list[str]:
	app = root / "commera"
	modules_file = app / "modules.txt"
	modules = modules_file.read_text().splitlines() if modules_file.is_file() else []
	fixtures = list((app / "fixtures").glob("*.json"))
	customizations = [
		path
		for module in modules
		if module.strip()
		for path in (app / module.strip().lower().replace(" ", "_").replace("-", "_") / "custom").glob(
			"*.json"
		)
	]

	errors = []
	for path in sorted(fixtures + customizations):
		rel = rel_path(root, path)
		try:
			data = json.loads(path.read_text())
		except json.JSONDecodeError as err:
			errors.append(
				f"[custom-field-commera-prefix] {rel}: Invalid fixture JSON ({err.msg} at line {err.lineno}, column {err.colno})."
			)
			continue
		except ValueError as err:
			errors.append(f"[custom-field-commera-prefix] {rel}: Invalid fixture JSON ({err}).")
			continue
		if path.parent.name == "custom":
			records = data.get("custom_fields", []) if isinstance(data, dict) else []
		else:
			records = data if isinstance(data, list) else [data]
			records = [
				record
				for record in records
				if isinstance(record, dict) and record.get("doctype") == "Custom Field"
			]
		for record in records:
			error = custom_field_name_error(rel, record.get("dt"), record.get("fieldname"), frozenset())
			if error:
				errors.append(error)
	return errors


def check_enqueue_call(rel: str, node: ast.Call, func_params: dict[str, set[str]]) -> list[str]:
	if not node.args:
		return []
	target = node.args[0]
	target_name = None
	if isinstance(target, ast.Name):
		target_name = target.id
	elif isinstance(target, ast.Constant) and isinstance(target.value, str):
		target_name = target.value.rsplit(".", 1)[-1]
	if not target_name or target_name not in func_params:
		return []
	params = func_params[target_name]
	problems = []
	for kw in node.keywords:
		if kw.arg and kw.arg in ENQUEUE_RESERVED_KWARGS and kw.arg in params:
			problems.append(
				f"[python-enqueue-reserved-kwargs] {rel}:{node.lineno}: frappe.enqueue({target_name}, {kw.arg}=...) "
				f"collides with Frappe's reserved enqueue parameter '{kw.arg}', so it never reaches {target_name}()."
			)
	return problems


def walk_loop_get_doc(
	node: ast.AST,
	rel: str,
	counts: Counter[str],
	locations: dict[str, list[int]],
	in_loop: bool = False,
) -> None:
	now_loop = in_loop or isinstance(node, ast.For | ast.AsyncFor | ast.While)
	if now_loop and isinstance(node, ast.Call):
		fn = ast.unparse(node.func)
		if fn in ("frappe.get_doc", "frappe.get_cached_doc"):
			is_create = bool(node.args) and isinstance(node.args[0], ast.Dict)
			if not is_create:
				counts[rel] += 1
				locations.setdefault(rel, []).append(node.lineno)
	for child in ast.iter_child_nodes(node):
		if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
			walk_loop_get_doc(child, rel, counts, locations, False)
		else:
			walk_loop_get_doc(child, rel, counts, locations, now_loop)


def check_portal_no_cache(rel: str, tree: ast.Module, source: str) -> list[str]:
	if "frappe.session.user" not in source:
		return []
	# Module-level `no_cache = 1` covers all early returns
	for stmt in tree.body:
		if isinstance(stmt, ast.Assign):
			for target in stmt.targets:
				if isinstance(target, ast.Name) and target.id == "no_cache":
					return []
	# Otherwise check get_context() sets context.no_cache before any Return
	for stmt in tree.body:
		if isinstance(stmt, ast.FunctionDef) and stmt.name == "get_context":
			if sets_no_cache_before_return(stmt.body):
				return []
			msg = (
				f"[python-portal-no-cache] {rel}:{stmt.lineno}: portal page reads frappe.session.user "
				"but does not set no_cache / context.no_cache before early returns."
			)
			return [msg]
	return []


def sets_no_cache_before_return(body: list[ast.stmt]) -> bool:
	for stmt in body:
		if isinstance(stmt, ast.Assign):
			for target in stmt.targets:
				if isinstance(target, ast.Attribute) and target.attr == "no_cache":
					return True
				if isinstance(target, ast.Name) and target.id == "no_cache":
					return True
		if any(isinstance(n, ast.Return) for n in ast.walk(stmt)):
			return False
	return False


def strip_js_comments(line: str) -> str:
	# Quick single-line comment strip ignoring http:// and https://
	return re.sub(r"(?<!:)//.*$", "", line)


def check_dashboard_rules(root: Path) -> list[str]:
	errors: list[str] = []
	src_dir = root / "dashboard" / "src"
	if not src_dir.is_dir():
		return errors

	rtl_counts: Counter[str] = Counter()
	rtl_lines: dict[str, list[int]] = {}
	dyn_style_counts: Counter[str] = Counter()
	dyn_style_lines: dict[str, list[int]] = {}
	missing_ar_counts: Counter[str] = Counter()
	missing_ar_lines: dict[str, list[int]] = {}

	ar_keys: set[str] | None = None
	ar_path = root / "commera" / "translations" / "ar.csv"
	if ar_path.is_file():
		ar_keys = set()
		with ar_path.open(newline="", encoding="utf-8") as handle:
			for row in csv.reader(handle):
				if row and len(row) >= 2 and row[1].strip():
					ar_keys.add(row[0])

	# Rule 4: data/ never renders (.vue files forbidden in dashboard/src/data/)
	data_dir = src_dir / "data"
	if data_dir.is_dir():
		for vue_file in sorted(data_dir.rglob("*.vue")):
			errors.append(
				f"[dashboard-directory-boundaries] {rel_path(root, vue_file)}: "
				"dashboard/src/data/ holds server resources/shapers only, never .vue components."
			)

	for path in sorted(src_dir.rglob("*")):
		if path.suffix not in {".js", ".ts", ".vue"} or not path.is_file():
			continue
		rel = rel_path(root, path)
		text = path.read_text(errors="ignore")
		lines = text.splitlines()

		# Rule 1: One door to the server
		if rel != "dashboard/src/data/api.js":
			for idx, raw in enumerate(lines, 1):
				code = strip_js_comments(raw)
				match = FORBIDDEN_DASHBOARD_API.search(code) or FRAPPE_UI_RAW_CALL_IMPORT.search(code)
				if match:
					errors.append(
						f"[dashboard-api-door] {rel}:{idx}: forbidden '{match.group(1)}'. "
						"Use useAdminRead/useAdminAction/useMethodRead/useMethodAction from data/api.js."
					)
				if rel not in DASHBOARD_FETCH_ALLOWLIST and RAW_FETCH_CALL.search(code):
					errors.append(
						f"[dashboard-api-door] {rel}:{idx}: forbidden raw fetch(). "
						"Use useAdminRead/useAdminAction/useMethodRead/useMethodAction from data/api.js."
					)

		# Rule 2: Never re-implement Frappe error stripping outside data/errors.js
		if rel != "dashboard/src/data/errors.js":
			for idx, raw in enumerate(lines, 1):
				if ERROR_STRIP_RE.search(strip_js_comments(raw)):
					errors.append(
						f"[dashboard-error-stripping] {rel}:{idx}: use errorMessage() from data/errors.js "
						"instead of stripping Frappe Error: prefixes inline."
					)

		# Rule 3: Top-level *Settings.vue panels auto-save per field; no Save button
		if rel.startswith("dashboard/src/components/settings/") and path.name.endswith("Settings.vue"):
			for idx, raw in enumerate(lines, 1):
				if SAVE_BUTTON_RE.search(raw):
					errors.append(
						f"[dashboard-settings-autosave] {rel}:{idx}: settings panels auto-save via "
						"useSettingsAutosave and must not add a Save button."
					)

		# Rule 4: ia/ never fetches; utils/ never imports pages/ or components/
		if rel.startswith("dashboard/src/ia/") and rel not in DASHBOARD_IA_FETCH_ALLOWLIST:
			for idx, raw in enumerate(lines, 1):
				if IA_FETCH_RE.search(strip_js_comments(raw)):
					errors.append(
						f"[dashboard-directory-boundaries] {rel}:{idx}: dashboard/src/ia/ holds client state "
						"only and must not fetch; move server calls to dashboard/src/data/."
					)
		if rel.startswith("dashboard/src/utils/"):
			for idx, raw in enumerate(lines, 1):
				if UTILS_APP_IMPORT_RE.search(strip_js_comments(raw)):
					errors.append(
						f"[dashboard-directory-boundaries] {rel}:{idx}: dashboard/src/utils/ must stay "
						"framework-level without importing pages/ or components/."
					)

		# Rule 6: Dynamic Tailwind class concatenation
		for idx, raw in enumerate(lines, 1):
			if DYNAMIC_TAILWIND_RE.search(strip_js_comments(raw)):
				errors.append(
					f"[dashboard-styling-tokens] {rel}:{idx}: dynamic Tailwind class concatenation breaks purge; "
					"use a static lookup map or object binding."
				)

		# Rule 7: No bare TODO (use `// ponytail: <ceiling>, <trigger>`)
		for idx, raw in enumerate(lines, 1):
			if BARE_TODO_RE.search(raw):
				errors.append(
					f"[dashboard-no-bare-todo] {rel}:{idx}: bare TODO is forbidden; use "
					"`// ponytail: <ceiling>, <trigger to revisit>` or fix now."
				)

		# Rule 10: plugin-api/ must never export internal chrome frames
		if rel.startswith("dashboard/src/plugin-api/"):
			for forbidden in sorted(PLUGIN_API_FORBIDDEN_EXPORTS):
				if re.search(rf"\bexport\b[^\n]*\b{forbidden}\b", text):
					errors.append(
						f"[dashboard-plugin-api-chrome] {rel}: never export '{forbidden}' from @commera/admin; "
						"plugins reach chrome only through usePage()/useCard()/useAction()."
					)

		# Rule 11: __() must take a single-line string literal (no template literals or + concatenation)
		for match in NON_LITERAL_I18N_RE.finditer(text):
			line_no = text.count("\n", 0, match.start()) + 1
			errors.append(
				f"[dashboard-i18n-literal] {rel}:{line_no}: __() first argument must be a plain string literal "
				"(use numbered placeholders like __('{0} orders', [count])), not a template literal or concatenation."
			)

		# Arabic translation presence check for literal __() strings (no bench required)
		if ar_keys is not None:
			seen_missing: set[str] = set()
			for match in LITERAL_I18N_RE.finditer(text):
				literal = match.group(2).replace("\\'", "'").replace('\\"', '"')
				if literal not in ar_keys and literal not in seen_missing:
					seen_missing.add(literal)
					line_no = text.count("\n", 0, match.start()) + 1
					missing_ar_counts[rel] += 1
					missing_ar_lines.setdefault(rel, []).append(line_no)

		# Rule 6 (.vue template checks): static/dynamic style=, hex colors, Rating readonly, physical LTR/RTL classes
		if path.suffix == ".vue":
			tpl_match = re.search(r"<template>(.*)</template>", text, re.S)
			if tpl_match:
				tpl_text = tpl_match.group(1)
				tpl_start_line = text.count("\n", 0, tpl_match.start()) + 1
				for rating_match in RATING_TAG_RE.finditer(tpl_text):
					if re.search(r"\breadonly\b", rating_match.group(0)):
						line_no = tpl_start_line + tpl_text.count("\n", 0, rating_match.start())
						errors.append(
							f"[dashboard-rating-no-readonly] {rel}:{line_no}: frappe-ui Rating ignores "
							"`readonly`; use `disabled` for read-only star ratings."
						)
				for offset, raw in enumerate(tpl_text.splitlines()):
					line_no = tpl_start_line + offset
					if STATIC_STYLE_ATTR_RE.search(raw):
						errors.append(
							f'[dashboard-styling-tokens] {rel}:{line_no}: static style="..." is forbidden; '
							"use frappe-ui/Tailwind tokens (or SwatchDot for user-picked colours)."
						)
					dyn_matches = DYNAMIC_STYLE_BIND_RE.findall(raw)
					if dyn_matches:
						dyn_style_counts[rel] += len(dyn_matches)
						dyn_style_lines.setdefault(rel, []).append(line_no)
					without_placeholder = PLACEHOLDER_HEX_RE.sub("", raw)
					if TEMPLATE_HEX_COLOR_RE.search(without_placeholder):
						errors.append(
							f"[dashboard-styling-tokens] {rel}:{line_no}: hardcoded hex colour in template; "
							"use frappe-ui semantic colour tokens."
						)
					phys_matches = PHYSICAL_RTL_CLASS_RE.findall(raw)
					if phys_matches:
						rtl_counts[rel] += len(phys_matches)
						rtl_lines.setdefault(rel, []).append(line_no)

	errors.extend(
		check_ratchet(
			"dashboard-logical-rtl",
			rtl_counts,
			DASHBOARD_PHYSICAL_RTL_BASELINE,
			rtl_lines,
			"Use logical RTL Tailwind classes (ms-*, me-*, ps-*, pe-*, text-start, text-end, rounded-s-*, border-s-*).",
		)
	)
	errors.extend(
		check_ratchet(
			"dashboard-no-dynamic-style",
			dyn_style_counts,
			DASHBOARD_DYNAMIC_STYLE_BASELINE,
			dyn_style_lines,
			"Avoid inline :style bindings; use frappe-ui components (e.g. Progress, SwatchDot) or Tailwind tokens.",
		)
	)
	errors.extend(
		check_ratchet(
			"dashboard-ar-translations",
			missing_ar_counts,
			DASHBOARD_MISSING_AR_BASELINE,
			missing_ar_lines,
			"Add Arabic translations for new __() strings to commera/translations/ar.csv.",
		)
	)
	errors.extend(check_dashboard_lockfiles(root))
	return errors


def check_dashboard_lockfiles(root: Path) -> list[str]:
	pkg_path = root / "dashboard" / "package.json"
	plock_path = root / "dashboard" / "package-lock.json"
	ylock_path = root / "dashboard" / "yarn.lock"
	if not (pkg_path.is_file() and plock_path.is_file() and ylock_path.is_file()):
		return []
	pkg = json.loads(pkg_path.read_text())
	deps = set(pkg.get("dependencies", {})) | set(pkg.get("devDependencies", {}))
	plock = json.loads(plock_path.read_text())
	pl_root = plock.get("packages", {}).get("", {})
	pl_deps = set(pl_root.get("dependencies", {})) | set(pl_root.get("devDependencies", {}))
	yl_text = ylock_path.read_text()

	errors = []
	for dep in sorted(deps - pl_deps):
		errors.append(
			f"[dashboard-lockfile-sync] dashboard/package-lock.json is missing '{dep}' from dashboard/package.json "
			"(CI runs npm ci; fix with `npm --prefix dashboard install --package-lock-only`)."
		)
	for dep in sorted(deps):
		if f'"{dep}@' not in yl_text and f"{dep}@" not in yl_text:
			errors.append(
				f"[dashboard-lockfile-sync] dashboard/yarn.lock is missing '{dep}' from dashboard/package.json "
				"(fix with `yarn --cwd dashboard install`)."
			)
	return errors


def check_no_tracked_plans_or_pr_media(root: Path) -> list[str]:
	errors = []
	paths = list_repo_files(root)
	for rel in paths:
		if BLOCKED_TRACKED_PATH_RE.match(rel):
			errors.append(
				f"[no-tracked-plans-or-pr-media] {rel}: tracked plans, archives, mockups, research notes, "
				"PR screenshots, and root PDFs are forbidden in git. Track work in GitHub issues and attach PR screenshots to the PR body."
			)
	return errors


def list_repo_files(root: Path) -> list[str]:
	git_dir = root / ".git"
	if git_dir.exists():
		res = subprocess.run(
			["git", "ls-files", "--cached", "--others", "--exclude-standard"],
			cwd=root,
			capture_output=True,
			text=True,
		)
		if res.returncode == 0:
			return sorted({line for line in res.stdout.splitlines() if (root / line).is_file()})
	# Fallback for zero-history snapshots without .git
	files = []
	for path in sorted(root.rglob("*")):
		if not path.is_file():
			continue
		rel = rel_path(root, path)
		if any(
			part in {"node_modules", ".venv", ".ruff_cache", ".git"} for part in path.relative_to(root).parts
		):
			continue
		files.append(rel)
	return files


def run_all_checks(root: Path) -> list[str]:
	errors: list[str] = []
	errors.extend(check_no_tracked_plans_or_pr_media(root))
	errors.extend(check_root_modules(root))
	errors.extend(check_api_root_modules(root))
	errors.extend(check_python_rules(root))
	errors.extend(check_custom_field_fixtures(root))
	errors.extend(check_dashboard_rules(root))
	return errors


def main(argv: list[str]) -> int:
	root = Path(argv[0]).resolve() if argv else Path.cwd().resolve()
	if not (root / "commera").is_dir():
		print(f"Error: '{root}' does not look like a Commera repository (missing commera/ directory).")
		return 2
	errors = run_all_checks(root)
	if errors:
		print(f"Repo policy check failed with {len(errors)} issue(s):\n")
		for err in errors:
			print(f"  - {err}")
		return 1
	return 0


if __name__ == "__main__":
	raise SystemExit(main(sys.argv[1:]))
