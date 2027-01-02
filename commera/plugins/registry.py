import difflib
import hashlib
import json
import os
import re

import frappe
from frappe.utils.data import cstr

from commera.plugins.hooks import is_supported_app
from commera.plugins.places import ICONS, NAME_PATTERN, PLACES, RECORD_DOCTYPES, RECORDLESS_PLACES
from commera.sdk import API_VERSION

CACHE_KEY = "commera:plugins"
CORE_ASSET_DIR = "commera/core_plugins"
BANNER_PATTERN = re.compile(r"commera-plugin-api:\s*(\d+)")
ENTRY_FIELDS = tuple(dict.fromkeys(field for spec in PLACES.values() for field in spec["fields"]))
CLIENT_FIELDS = (
	"key",
	"app",
	"place",
	"name",
	"label",
	"icon",
	"keywords",
	"order",
	"sidebar",
	"fullscreen",
	"collapseSidebar",
	"doctype",
	"confirm",
	"module_url",
	"error",
)


def get_registry() -> dict:
	if frappe.conf.developer_mode:
		return get_plugin_entries()

	return frappe.cache.get_value(CACHE_KEY, generator=get_plugin_entries)


def clear_registry_cache():
	frappe.cache.delete_value(CACHE_KEY)


def get_visible_plugins(user: str) -> dict:
	registry = get_registry()
	entries = [
		entry
		for entry in registry["entries"]
		if has_required_access(entry, user)
		and (entry["place"] not in RECORDLESS_PLACES or passes_condition(entry))
	]
	return {
		"apps": {app: registry["apps"][app] for app in dict.fromkeys(entry["app"] for entry in entries)},
		"entries": [get_client_entry(entry) for entry in entries],
	}


def get_client_entry(entry: dict) -> dict:
	return {field: entry.get(field) for field in CLIENT_FIELDS} | {
		"has_condition": bool(entry["condition"]) and entry["place"] not in RECORDLESS_PLACES,
		"has_method": bool(entry["method"]),
	}


def resolve_record_plugins(place_prefix: str, name: str | int, user: str) -> list[str]:
	doctype = RECORD_DOCTYPES[place_prefix]
	return [
		entry["key"]
		for entry in get_registry()["entries"]
		if entry["place"].startswith(f"{place_prefix}/")
		and has_required_access(entry, user)
		and passes_condition(entry, doctype, name)
	]


def get_registry_entry(key: str) -> dict | None:
	return next((entry for entry in get_registry()["entries"] if entry["key"] == key), None)


def has_required_access(entry: dict, user: str) -> bool:
	return not entry["requires"] or bool(frappe.has_permission(entry["requires"], "read", user=user))


def passes_condition(entry: dict, *arguments) -> bool:
	if not entry["condition"]:
		return True
	try:
		return bool(frappe.get_attr(entry["condition"])(*arguments))
	except Exception:
		reference_doctype, reference_name = arguments[:2] if len(arguments) == 2 else (None, None)
		frappe.log_error(
			title=f"Commera plugin {entry['key']} condition failed"[:140],
			message=f"condition={entry['condition']!r} args={arguments!r}\n\n{frappe.get_traceback()}",
			reference_doctype=reference_doctype,
			reference_name=reference_name,
		)
		return False


def get_plugin_entries() -> dict:
	registry = {"apps": {}, "entries": [], "problems": []}
	installed_apps = frappe.get_installed_apps()
	for app in installed_apps:
		if app != "commera" and is_supported_app(app):
			add_plugin_entries(registry, app)
	for app in get_core_plugin_apps():
		# An app that ships its own plugin replaces the one Commera ships for it.
		if app in installed_apps and app not in registry["apps"]:
			add_plugin_entries(registry, app, owner="commera")
	return registry


def get_core_plugin_apps() -> list[str]:
	path = get_asset_path(CORE_ASSET_DIR, "")
	return sorted(os.listdir(path)) if os.path.isdir(path) else []


def get_asset_dir(app: str, owner: str) -> str:
	return f"{app}/commera" if owner == app else f"{CORE_ASSET_DIR}/{app}"


def add_plugin_entries(registry: dict, app: str, owner: str | None = None):
	owner = owner or app
	asset_dir = get_asset_dir(app, owner)
	path = get_asset_path(asset_dir, "manifest.json")
	if not os.path.isfile(path):
		if owner == app and has_plugin_source_dir(app):
			add_problem(
				registry,
				app,
				"manifest.json",
				f"is not built yet (expected {path}). Run bench build --app {owner}.",
			)
		return

	try:
		# nosemgrep: frappe-security-file-traversal  # path is inside the app's built assets
		with open(path) as manifest_file:
			manifest = json.load(manifest_file)
	except json.JSONDecodeError as err:
		add_problem(
			registry,
			app,
			"manifest.json",
			f"contains invalid JSON at {path} (line {err.lineno}, column {err.colno}: {err.msg}). "
			f"Run bench build --app {owner}.",
		)
		return
	except ValueError as err:
		add_problem(
			registry, app, "manifest.json", f"could not be read ({err}). Run bench build --app {owner}."
		)
		return
	if not isinstance(manifest, dict) or not isinstance(manifest.get("entries"), list):
		add_problem(registry, app, "manifest.json", f"isn't valid. Run bench build --app {owner}.")
		return

	registry["apps"][app] = {"title": get_app_title(app)}
	icon_url = get_icon_url(asset_dir, manifest.get("icon"))
	if not icon_url and owner != app:
		icon_url = get_apps_screen_logo(app)
	if icon_url:
		registry["apps"][app]["icon_url"] = icon_url
	version_error = get_version_error(manifest)
	taken = set()
	for manifest_entry in manifest["entries"]:
		entry = get_entry(app, manifest_entry if isinstance(manifest_entry, dict) else {}) | {"owner": owner}
		if reason := get_invalid_reason(entry, taken):
			add_problem(registry, app, f"{entry['place']}/{entry['name']}", reason)
			continue
		taken.add(get_uniqueness_key(entry))
		registry["entries"].append(add_module_url(entry, version_error))


def add_problem(registry: dict, app: str, subject: str, reason: str):
	message = f"{subject}: {reason}"
	frappe.log_error(title=f"Commera plugin {app}:{subject} skipped", message=message)
	registry["problems"].append({"app": app, "message": message})


def get_app_title(app: str) -> str:
	titles = frappe.get_hooks("commera_plugin_title", app_name=app) or frappe.get_hooks(
		"app_title", app_name=app
	)
	return (titles or [app])[0]


def get_version_error(manifest: dict) -> str | None:
	if manifest.get("api_version") != API_VERSION:
		return (
			f"Built for Commera API {manifest.get('api_version')}, not {API_VERSION}. "
			"Rebuild it with the current @commera/plugin-kit."
		)


def get_entry(app: str, manifest_entry: dict) -> dict:
	place, name = cstr(manifest_entry.get("place")), cstr(manifest_entry.get("name"))
	place_fields = PLACES.get(place, {}).get("fields", ())
	entry = {field: manifest_entry.get(field) if field in place_fields else None for field in ENTRY_FIELDS}
	if place == "pages" and entry["sidebar"] is None:
		entry["sidebar"] = True
	return entry | {
		"key": f"{app}:{place}:{name}",
		"app": app,
		"place": place,
		"name": name,
		"module": manifest_entry.get("module"),
		"hash": manifest_entry.get("hash"),
	}


def get_uniqueness_key(entry: dict) -> str:
	return entry["place"] if PLACES[entry["place"]].get("single") else entry["key"]


def get_invalid_reason(entry: dict, taken: set) -> str | None:
	spec = PLACES.get(entry["place"])
	if not spec:
		matches = difflib.get_close_matches(entry["place"], PLACES, n=1)
		hint = f" Did you mean '{matches[0]}'?" if matches else ""
		return f"Place '{entry['place']}' isn't supported by this Commera.{hint} Valid places: {', '.join(sorted(PLACES))}."
	if not NAME_PATTERN.fullmatch(entry["name"]):
		return (
			f"Name {entry['name']!r} must be 1-40 characters of a-z, 0-9, and -, "
			"starting with a letter or digit."
		)
	if get_uniqueness_key(entry) in taken:
		return f"{entry['app']} already has an entry here."
	if missing := [field for field in spec["required"] if entry[field] in (None, "")]:
		return f"{', '.join(missing)} is required."
	if entry["icon"] and entry["icon"] not in ICONS:
		matches = difflib.get_close_matches(entry["icon"], ICONS, n=1)
		hint = f" Did you mean '{matches[0]}'?" if matches else ""
		return f"Icon '{entry['icon']}' isn't in Commera's icon set.{hint}"
	if entry["requires"] and not frappe.db.exists("DocType", entry["requires"]):
		return f"requires names DocType '{entry['requires']}', which doesn't exist."
	if entry["doctype"]:
		issingle = frappe.db.get_value("DocType", entry["doctype"], "issingle")
		if issingle is None:
			return f"doctype '{entry['doctype']}' does not exist (run bench migrate or check the spelling)."
		if not issingle:
			return f"doctype '{entry['doctype']}' isn't a Single DocType."
	return get_module_reason(entry, spec) or get_function_reason(entry)


def get_module_reason(entry: dict, spec: dict) -> str | None:
	module = entry["module"]
	if spec["module"] == "required" and not module:
		return "It has no built module."
	if spec["module"] == "none" and module:
		return f"{entry['place']} is declared by its plugin block alone; remove the template."
	if spec["module"] == "optional" and bool(module) == bool(entry["method"] or entry["doctype"]):
		return "It needs exactly one of a template or a declared method or doctype."
	if module and not is_contained_asset(module, ".js"):
		return f"Module {module} must be a .js file inside public/commera/."


def is_contained_asset(relative_path: str, extension: str) -> bool:
	return (
		isinstance(relative_path, str)
		and relative_path.endswith(extension)
		and os.path.normpath(relative_path) == relative_path
		and not relative_path.startswith(("/", ".."))
	)


def get_icon_url(asset_dir: str, icon: str | None) -> str | None:
	if not icon or not is_contained_asset(icon, ".svg"):
		return None
	path = get_asset_path(asset_dir, icon)
	if not os.path.isfile(path):
		return None
	# nosemgrep: frappe-security-file-traversal  # path is inside the app's built assets
	with open(path, "rb") as icon_file:
		digest = hashlib.sha256(icon_file.read()).hexdigest()[:8]
	return f"/assets/{asset_dir}/{icon}?v={digest}"


def get_apps_screen_logo(app: str) -> str | None:
	return next((screen.get("logo") for screen in frappe.get_hooks("add_to_apps_screen", app_name=app)), None)


def has_plugin_source_dir(app: str) -> bool:
	try:
		app_root = os.path.dirname(frappe.get_app_path(app))
	except Exception:
		return False
	return os.path.isdir(os.path.join(app_root, "commera"))


def resolve_app_function(
	app: str, path: str, *, require_whitelist: bool = False
) -> tuple[object | None, str | None]:
	# Keeps an app from pointing a condition or method at frappe internals or another app.
	path = cstr(path)
	if not path.startswith(f"{app}."):
		return None, f"'{path}' must start with '{app}.' (cannot point outside {app})."
	try:
		obj = frappe.get_attr(path)
	except (ImportError, ModuleNotFoundError) as err:
		return None, f"could not import '{path}': {type(err).__name__}: {err}"
	except AttributeError:
		module_path, _, attr = path.rpartition(".")
		hint = ""
		try:
			module = frappe.get_module(module_path)
			matches = difflib.get_close_matches(
				attr, [name for name in dir(module) if not name.startswith("_")], n=1
			)
			if matches:
				hint = f" Did you mean '{module_path}.{matches[0]}'?"
		except Exception:
			pass
		return None, f"'{attr}' was not found in module '{module_path}'.{hint}"
	except Exception as err:
		return None, f"failed to load '{path}': {type(err).__name__}: {err}"
	if not callable(obj):
		return None, f"'{path}' resolved to {type(obj).__name__}, expected a callable function."
	if require_whitelist and obj not in frappe.whitelisted:
		return None, f"'{path}' exists, but is not decorated with @frappe.whitelist()."
	return obj, None


def get_function_reason(entry: dict) -> str | None:
	app = entry["owner"]
	if entry["condition"]:
		_fn, reason = resolve_app_function(app, entry["condition"], require_whitelist=False)
		if reason:
			return f"condition {reason}"
	if entry["method"]:
		_fn, reason = resolve_app_function(app, entry["method"], require_whitelist=True)
		if reason:
			return f"method {reason}"
	return None


def get_whitelisted_method(app: str, path: str):
	method, _reason = resolve_app_function(app, path, require_whitelist=True)
	return method


def get_app_function(app: str, path: str):
	fn, _reason = resolve_app_function(app, path, require_whitelist=False)
	return fn


def add_module_url(entry: dict, version_error: str | None) -> dict:
	if version_error:
		return entry | {"error": version_error}
	if not entry["module"]:
		return entry

	app, module = entry["app"], entry["module"]
	owner = entry["owner"]
	asset_dir = get_asset_dir(app, owner)
	path = get_asset_path(asset_dir, module)
	if not os.path.isfile(path):
		return entry | {"error": f"{module} isn't built. Run bench build --app {owner}."}

	# nosemgrep: frappe-security-file-traversal  # path is inside the app's built assets
	with open(path) as module_file:
		banner = BANNER_PATTERN.search(module_file.readline())
	if not banner:
		return entry | {"error": f"{module} wasn't built with @commera/plugin-kit."}
	if int(banner.group(1)) != API_VERSION:
		return entry | {"error": f"{module} is built for Commera API {banner.group(1)}, not {API_VERSION}."}

	return entry | {"module_url": f"/assets/{asset_dir}/{module}?v={cstr(entry['hash'])}"}


def get_asset_path(asset_dir: str, relative_path: str) -> str:
	# The served copy, so a module built but never linked into sites/assets reads as not built.
	return os.path.join(frappe.local.sites_path, "assets", asset_dir, relative_path)


def print_plugin_problems():
	clear_registry_cache()
	for problem in get_plugin_entries()["problems"]:
		print(f"{problem['app']} plugin skipped: {problem['message']}")
