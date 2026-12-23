import re
from itertools import count, islice

import frappe
from frappe.model.naming import append_number_if_name_exists
from frappe.utils.background_jobs import is_job_enqueued
from frappe.website.path_resolver import PathResolver

from commera.storefront_access import has_theme_page

# ASCII punctuation and spaces only, so a title in another script keeps its letters.
SLUG_SEPARATORS = re.compile(r"[\s!-/:-@\[-`{-~]+")
# A name and its address, "plugin-<name>-<number>", both fit a Data field of 140 characters.
SLUG_LENGTH = 120

# The empty page that Studio's own editor starts with.
ROOT_BLOCK = {
	"componentId": "root",
	"componentName": "div",
	"blockName": "body",
	"originalElement": "body",
	"children": [],
	"baseStyles": {
		"display": "flex",
		"flexDirection": "row",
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
		}
	).insert()
	frappe.get_doc(
		{
			"doctype": "Studio Page",
			"studio_app": app.name,
			# Studio refuses a page title with a slash.
			"page_title": re.sub(r"[/\\]", "-", title),
			"route": "/home",
			"draft_blocks": [ROOT_BLOCK],
		}
	).insert()
	return app.name


def get_slug(title: str) -> str:
	return SLUG_SEPARATORS.sub("-", (title or "").lower())[:SLUG_LENGTH].strip("-") or "plugin"


def get_free_route(app_name: str) -> str:
	"""Studio serves /<route> ahead of every website page, so an app named "products" must not take /products."""
	base = f"plugin-{app_name}"
	candidates = (f"{base}-{number}" if number else base for number in count())
	free_routes = (route for route in islice(candidates, 10) if not is_route_taken(route))
	# A page that answers every address leaves no free one, so stop looking.
	return next(free_routes, f"{base}-{frappe.generate_hash(length=6)}")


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


def is_rebuilding(studio_app: str) -> bool:
	return is_job_enqueued(get_rebuild_job_id(studio_app))


def get_rebuild_job_id(studio_app: str) -> str:
	return f"commera-custom-plugin-build::{studio_app}"
