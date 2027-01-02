import re

import frappe
from frappe import _
from frappe.model.naming import append_number_if_name_exists
from frappe.utils import add_to_date
from frappe.utils.background_jobs import is_job_enqueued
from frappe.website.path_resolver import PathResolver

from commera.storefront.access import has_theme_page

# ASCII punctuation and spaces only, so a title in another script keeps its letters.
SLUG_SEPARATORS = re.compile(r"[\s!-/:-@\[-`{-~]+")
# In bytes: a name also becomes a file name, and a letter outside ASCII takes up to four bytes.
SLUG_BYTES = 120
# Studio publishes the pages first and then builds, without telling Commera.
BUILD_MINUTES = 2

# The page that Studio's own editor starts with, stacking its blocks.
ROOT_BLOCK = {
	"componentId": "root",
	"componentName": "div",
	"blockName": "body",
	"originalElement": "body",
	"baseStyles": {
		"display": "flex",
		"flexDirection": "column",
		"flexShrink": 0,
		"width": "inherit",
		"overflowX": "hidden",
		"height": "100%",
	},
}


def create_studio_app(title: str) -> str:
	"""A new app that can run in the dashboard, with one draft page as its home."""
	app_name = append_number_if_name_exists("Studio App", get_slug(title))
	app = frappe.get_doc(
		{
			"doctype": "Studio App",
			"app_name": app_name,
			"app_title": title,
			"route": get_free_route(app_name),
			"publish_as_island": 1,
			"show_on_desktop": 0,
		}
	).insert()
	frappe.get_doc(
		{
			"doctype": "Studio Page",
			"studio_app": app.name,
			# Studio refuses a page title with a slash.
			"page_title": re.sub(r"[/\\]", "-", title),
			"route": "/home",
			"draft_blocks": [ROOT_BLOCK | {"children": [get_starter_text()]}],
		}
	).insert()
	return app.name


def get_starter_text() -> dict:
	"""Studio builds nothing for a page without a component, so an empty page could never go live."""
	return {
		"componentId": "TextBlock-starter",
		"componentName": "TextBlock",
		"componentProps": {"text": _("This page is ready to build in Studio."), "fontSize": "text-base"},
		"baseStyles": {"padding": "20px"},
		"children": [],
	}


def get_slug(title: str) -> str:
	slug = SLUG_SEPARATORS.sub("-", (title or "").lower()).encode()[:SLUG_BYTES]
	return slug.decode(errors="ignore").strip("-") or "plugin"


def get_free_route(app_name: str) -> str:
	"""Studio serves /<route> ahead of every website page, so an app named "products" must not take /products."""
	base = f"plugin-{app_name}"
	for number in range(10):
		route = f"{base}-{number}" if number else base
		if not is_route_taken(route):
			return route
	# A page that answers every address leaves no free one, so stop looking.
	return f"{base}-{frappe.generate_hash(length=6)}"


def is_route_taken(route: str) -> bool:
	return bool(
		frappe.db.exists("Studio App", {"route": route})
		or has_theme_page(route)
		or PathResolver(route).is_valid_path()
	)


def get_linkable_studio_apps() -> list[dict]:
	"""Apps without a custom plugin. An exported app can't change here, so it must already be an island."""
	linked = frappe.get_all("Commera Custom Plugin", pluck="studio_app")
	apps = frappe.get_list(
		"Studio App",
		filters={"name": ["not in", linked or [""]]},
		or_filters={"is_standard": 0, "publish_as_island": 1},
		fields=["name", "app_title as title"],
		order_by="app_title asc",
		limit=0,
	)
	published = set(
		frappe.get_all(
			"Studio Page",
			filters={"studio_app": ["in", [app.name for app in apps] or [""]], "published": 1},
			pluck="studio_app",
		)
	)
	return [app | {"is_published": app.name in published} for app in apps]


def rebuild_studio_app(studio_app: str):
	frappe.enqueue_doc(
		"Studio App",
		studio_app,
		"build_app_bundle",
		queue="long",
		timeout=900,
		job_id=get_rebuild_job_id(studio_app),
		deduplicate=True,
		enqueue_after_commit=True,
	)


def has_island_build(studio_app: str) -> bool:
	try:
		return bool(frappe.get_cached_doc("Studio App", studio_app).get_assets_from_manifest("island"))
	except frappe.DoesNotExistError:
		frappe.logger("commera").warning(
			"Studio App '%s' linked by a custom plugin no longer exists.", studio_app
		)
		return False


def is_building(studio_app: str) -> bool:
	return is_job_enqueued(get_rebuild_job_id(studio_app)) or bool(
		frappe.db.exists(
			"Studio Page",
			{
				"studio_app": studio_app,
				"published": 1,
				"modified": (">", add_to_date(None, minutes=-BUILD_MINUTES)),
			},
		)
	)


def get_rebuild_job_id(studio_app: str) -> str:
	return f"commera-custom-plugin-build::{studio_app}"
