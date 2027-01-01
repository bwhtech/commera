#!/usr/bin/env python3
"""Verify @commera/sdk endpoints and webhook constants stay aligned with Commera's Python backend."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API_DIR = ROOT / "commera" / "api" / "storefront"
SDK_DIR = ROOT / "headless" / "packages" / "sdk" / "src"

TRANSPORT_CALL = re.compile(r'transport\.(get|post)(?:<[\s\S]*?>)?\(\s*"([a-z0-9_]+\.[a-z0-9_]+)"')
TS_STRING = re.compile(r'"([a-z0-9_-]+)"')


def extract_storefront_endpoints() -> dict[str, set[str]]:
	endpoints: dict[str, set[str]] = {}
	for path in sorted(API_DIR.glob("*.py")):
		if path.name == "__init__.py":
			continue
		tree = ast.parse(path.read_text(), filename=str(path))
		module = path.stem
		for node in tree.body:
			if not isinstance(node, ast.FunctionDef):
				continue
			methods = get_allowed_http_methods(node)
			if methods:
				endpoints[f"{module}.{node.name}"] = methods
	return endpoints


def get_allowed_http_methods(node: ast.FunctionDef) -> set[str]:
	methods: set[str] = set()
	for dec in node.decorator_list:
		if not isinstance(dec, ast.Call):
			continue
		name = ast.unparse(dec.func)
		if name == "rate_limited_guest_api" and dec.args:
			if isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
				methods.add(dec.args[0].value.upper())
		elif name.endswith("whitelist"):
			kw = next((k for k in dec.keywords if k.arg == "methods"), None)
			if kw and isinstance(kw.value, ast.List | ast.Tuple):
				for item in kw.value.elts:
					if isinstance(item, ast.Constant) and isinstance(item.value, str):
						methods.add(item.value.upper())
			else:
				methods.update({"GET", "POST"})
	return methods


def extract_python_constant(path: Path, name: str):
	tree = ast.parse(path.read_text(), filename=str(path))
	for node in tree.body:
		if isinstance(node, ast.Assign):
			for target in node.targets:
				if isinstance(target, ast.Name) and target.id == name:
					return ast.literal_eval(node.value)
		elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
			if node.target.id == name and node.value is not None:
				return ast.literal_eval(node.value)
	raise KeyError(f"{name} not found in {path}")


def check_sdk_endpoints(endpoints: dict[str, set[str]]) -> list[str]:
	errors: list[str] = []
	found_calls = 0
	for path in sorted((SDK_DIR / "resources").glob("*.ts")):
		source = path.read_text()
		for match in TRANSPORT_CALL.finditer(source):
			found_calls += 1
			verb = match.group(1).upper()
			target = match.group(2)
			allowed = endpoints.get(target)
			if allowed is None:
				errors.append(f"{path.relative_to(ROOT)}: unknown storefront endpoint '{target}'")
			elif verb not in allowed:
				errors.append(
					f"{path.relative_to(ROOT)}: endpoint '{target}' allows {sorted(allowed)}, not {verb}"
				)
	if found_calls == 0:
		errors.append("No transport calls found in headless/packages/sdk/src/resources/*.ts")
	return errors


def check_webhook_contract() -> list[str]:
	errors: list[str] = []
	py_events = list(extract_python_constant(ROOT / "commera" / "sdk" / "events.py", "WEBHOOK_EVENTS"))
	webhooks_ts = (SDK_DIR / "webhooks" / "index.ts").read_text()

	block = re.search(r"export const WEBHOOK_EVENTS = \[(.*?)\] as const;", webhooks_ts, re.S)
	if not block:
		return ["Could not locate WEBHOOK_EVENTS in headless/packages/sdk/src/webhooks/index.ts"]
	ts_events = TS_STRING.findall(block.group(1))
	if ts_events != py_events:
		errors.append(f"WEBHOOK_EVENTS mismatch: sdk={ts_events!r} != python={py_events!r}")

	webhooks_py = ROOT / "commera" / "events" / "webhooks.py"
	header_checks = (
		("WEBHOOK_SIGNATURE_HEADER", "SIGNATURE_HEADER"),
		("WEBHOOK_EVENT_HEADER", "EVENT_HEADER"),
		("WEBHOOK_EVENT_ID_HEADER", "EVENT_ID_HEADER"),
		("TEST_WEBHOOK_EVENT", "TEST_EVENT"),
	)
	for ts_name, py_name in header_checks:
		expected = str(extract_python_constant(webhooks_py, py_name)).lower()
		match = re.search(rf'export const {ts_name} = "([^"]+)";', webhooks_ts)
		actual = match.group(1).lower() if match else None
		if actual != expected:
			errors.append(f"{ts_name} mismatch: sdk={actual!r} != python={expected!r}")

	return errors


def main() -> int:
	endpoints = extract_storefront_endpoints()
	errors = check_sdk_endpoints(endpoints) + check_webhook_contract()
	if errors:
		print("SDK contract check failed:")
		for error in errors:
			print(f"  - {error}")
		return 1
	print(f"SDK contract OK ({len(endpoints)} storefront endpoints indexed).")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
