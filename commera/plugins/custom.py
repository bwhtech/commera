from dataclasses import dataclass, field
from enum import StrEnum
from functools import cached_property

import frappe
from frappe import _

from commera.platform.roles import has_app_permission, is_commera_admin
from commera.plugins.studio import has_island_build, is_building


class PluginState(StrEnum):
	LIVE = "live"
	DRAFT = "draft"
	BUILDING = "building"
	BUILD_FAILED = "build_failed"
	OFF = "off"


@dataclass
class CustomPlugin:
	"""A plugin built on the site: a Commera Custom Plugin record joined to its Studio app."""

	name: str
	title: str
	icon: str | None
	studio_app: str
	enabled: bool
	share_with_users: bool
	hidden_pages: list[str]
	is_island: bool
	# Published pages, the app's home first and the rest by title.
	pages: list[dict] = field(default_factory=list)

	@cached_property
	def state(self) -> PluginState:
		if not self.enabled:
			return PluginState.OFF
		if not self.pages:
			return PluginState.DRAFT
		if self.is_island and has_island_build(self.studio_app):
			return PluginState.LIVE
		return PluginState.BUILDING if is_building(self.studio_app) else PluginState.BUILD_FAILED

	@property
	def key(self) -> str:
		"""Its app key in the boot. It holds a slash, so no installed app can have the same one."""
		return f"custom/{self.name}"

	@property
	def studio_url(self) -> str:
		return get_studio_url(self.studio_app)

	@property
	def listable_pages(self) -> list[dict]:
		"""A page with a route parameter needs a record to open, so a menu can't link to it."""
		return [page for page in self.pages if ":" not in page["route"]]

	@property
	def has_root_page(self) -> bool:
		return any(not page["route"].strip("/") for page in self.pages)

	@property
	def sidebar_pages(self) -> list[dict]:
		return [page for page in self.listable_pages if page["name"] not in self.hidden_pages]

	def is_visible_to(self, user: str) -> bool:
		if self.state in (PluginState.OFF, PluginState.DRAFT):
			return False
		return self.share_with_users or is_commera_admin(user)

	def get_entries(self) -> list[dict]:
		if self.state != PluginState.LIVE:
			return []
		pages = self.sidebar_pages
		entries = [self.get_entry(page, order) for order, page in enumerate(pages)]
		if len(entries) == 1:
			entries[0] |= {"label": self.title, "keywords": [pages[0]["title"].lower()]}
		return entries

	def get_entry(self, page: dict, order: int) -> dict:
		name = page["route"].strip("/")
		return {
			"key": f"{self.key}:pages:{name}",
			"app": self.key,
			"place": "pages",
			"name": name,
			"label": page["title"],
			"icon": self.icon,
			"order": order,
		}


def get_studio_url(studio_app: str) -> str:
	return f"/studio/app/{studio_app}"


def has_studio_islands() -> bool:
	"""Studio apps run inside another frontend since frappe/frappe#48205."""
	return bool(
		frappe.db.exists("DocType", "Studio App")
		and frappe.get_meta("Studio App").has_field("publish_as_island")
	)


def check_studio_islands():
	if not has_studio_islands():
		frappe.throw(
			_(
				"Custom plugins require a newer version of Frappe with Studio App island support (publish_as_island)."
			),
			frappe.ValidationError,
		)


def can_build_custom_plugins(user: str | None = None) -> bool:
	user = user or frappe.session.user
	return (
		has_studio_islands()
		and has_app_permission(user)
		and all(
			frappe.has_permission(doctype, "write", user=user) for doctype in ("Studio App", "Studio Page")
		)
	)


def get_visible_custom_plugins(user: str) -> dict:
	"""Custom plugins in the shape of `registry.get_visible_plugins`. Studio publishes without telling
	Commera, so nothing here is cached."""
	plugins = [plugin for plugin in get_custom_plugins() if plugin.is_visible_to(user)]
	can_build = can_build_custom_plugins(user) if plugins else False
	return {
		"apps": {
			plugin.key: {
				"title": plugin.title,
				"studio_app": plugin.studio_app,
				"state": plugin.state,
				"has_root_page": plugin.has_root_page,
				"studio_url": plugin.studio_url if can_build else None,
			}
			for plugin in plugins
		},
		"entries": [entry for plugin in plugins for entry in plugin.get_entries()],
	}


def get_custom_plugins() -> list[CustomPlugin]:
	"""Every custom plugin by title, whatever its state and whoever asks."""
	if not has_studio_islands():
		return []

	records = get_records()
	pages = get_published_pages([record.studio_app for record in records])
	return [
		CustomPlugin(
			**record | {"hidden_pages": frappe.parse_json(record.hidden_pages or "[]")},
			pages=pages.get(record.studio_app, []),
		)
		for record in records
	]


def get_records() -> list[dict]:
	plugin = frappe.qb.DocType("Commera Custom Plugin")
	studio_app = frappe.qb.DocType("Studio App")
	return (
		frappe.qb.from_(plugin)
		.left_join(studio_app)
		.on(studio_app.name == plugin.studio_app)
		.select(
			plugin.name,
			plugin.title,
			plugin.icon,
			plugin.studio_app,
			plugin.enabled,
			plugin.share_with_users,
			plugin.hidden_pages,
			studio_app.publish_as_island.as_("is_island"),
		)
		.orderby(plugin.title)
		.run(as_dict=True)
	)


def get_published_pages(studio_apps: list[str]) -> dict[str, list[dict]]:
	if not studio_apps:
		return {}
	page = frappe.qb.DocType("Studio Page")
	studio_app = frappe.qb.DocType("Studio App")
	rows = (
		frappe.qb.from_(page)
		.inner_join(studio_app)
		.on(studio_app.name == page.studio_app)
		.select(page.name, page.page_title.as_("title"), page.route, page.studio_app, studio_app.app_home)
		.where(page.studio_app.isin(studio_apps))
		.where(page.published == 1)
		.run(as_dict=True)
	)
	pages = {}
	for row in sorted(rows, key=lambda row: (row.name != row.app_home, (row.title or "").lower())):
		pages.setdefault(row.studio_app, []).append(
			{"name": row.name, "title": row.title or row.route, "route": row.route}
		)
	return pages
