# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.core.doctype.file.utils import decode_file_content
from frappe.utils.data import sha256_hash

from commera import telemetry
from commera.api.admin.theme import activate_theme, build_theme_settings
from commera.shop_themes.doctype.shop_theme.shop_theme import (
	EDITOR_ROLES,
	get_theme_context,
	resolve_active_theme,
)
from commera.shop_themes.preview_entries import PREVIEW_ENTRY_PAGES, list_entries, resolve_entry
from commera.shop_themes.section_text import is_overlay, without_source_hashes
from commera.shop_themes.sections import (
	get_image_url,
	get_pages,
	get_section_schema,
	get_theme_json,
	list_theme_files,
	resolve_inherited_layout,
)

MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024
THUMBNAIL_FIELDS = {"light": "thumbnail", "dark": "thumbnail_dark"}


def get_editable_theme_context(theme):
	frappe.only_for(EDITOR_ROLES)

	if not frappe.db.exists("Shop Theme", theme):
		frappe.throw(_("Theme {0} is not installed on this site").format(theme), frappe.DoesNotExistError)

	theme_context = get_theme_context(theme)
	if theme_context["theme_type"] != "Sections":
		frappe.throw(_("{0} is a Classic theme, so it has no layouts to edit.").format(theme))
	return theme_context


def validate_page(theme_context, page):
	if page not in get_pages(theme_context["dirs"]):
		frappe.throw(_("{0} has no layout for page {1}.").format(theme_context["theme_name"], page))


def get_section_schemas(theme_dirs):
	schemas = []
	for section_type in list_theme_files(theme_dirs, "sections"):
		schema = get_section_schema(theme_dirs, section_type)
		if schema:
			schemas.append({**schema, "type": section_type})
	return sorted(schemas, key=lambda schema: (schema.get("category") or "", schema.get("name") or ""))


def get_theme_image_urls(theme_context, schemas, layouts):
	"""Where each image inside the theme is served, by its path in the theme."""
	schema_by_type = {schema["type"]: schema for schema in schemas}
	paths = set()
	for schema in schemas:
		for owner_schema in (schema, *(schema.get("blocks") or {}).values()):
			paths.update(setting.get("default") for setting in get_image_settings(owner_schema))
	for layout in [layout for layout in layouts if layout]:
		for section in layout.get("sections") or []:
			schema = schema_by_type.get(section.get("type")) or {}
			paths.update(get_images(section, schema))
			for block in section.get("blocks") or []:
				paths.update(get_images(block, (schema.get("blocks") or {}).get(block.get("type")) or {}))

	theme_paths = [path for path in paths if isinstance(path, str) and not path.startswith(("/", "http"))]
	return {path: url for path in theme_paths if (url := get_image_url(theme_context, path))}


def get_image_settings(schema):
	return [setting for setting in schema.get("settings") or [] if setting.get("type") == "image"]


def get_images(owner, schema):
	settings = owner.get("settings") or {}
	return [settings.get(setting["id"]) for setting in get_image_settings(schema)]


def get_theme_layout_name(theme, page):
	return frappe.db.get_value("Theme Layout", {"theme": theme, "page": page})


def parse_layout(layout):
	return frappe.parse_json(layout) if layout else None


def get_parent_layout(theme_context, page):
	rows = read_layout_rows(theme_context, page)
	return get_snapshot_layout(theme_context, page, rows, theme_context["names"][1:])


def build_layout_state(theme_context, page):
	"""The editor's layouts and revision, all from one read of the stored rows past the layout cache,
	so the revision always describes the layouts the editor shows."""
	rows = read_layout_rows(theme_context, page)
	saved = rows.get(theme_context["theme_name"]) or frappe._dict()
	published_layout = parse_layout(saved.published_layout)
	if is_overlay(published_layout):
		# Live translations of an inherited page: the editor sees them laid over it, as the shop does.
		published_layout = None
		default_layout = get_snapshot_layout(theme_context, page, rows, theme_context["names"])
	else:
		default_layout = get_snapshot_layout(theme_context, page, rows, theme_context["names"][1:])

	# Source hashes stay server-side: the editor sends layouts without them, and save restores them.
	default_layout = without_source_hashes(default_layout)
	published_layout = without_source_hashes(published_layout)
	live_layout = published_layout or default_layout
	draft_layout = without_source_hashes(parse_layout(saved.draft_layout)) or live_layout
	return {
		"page": page,
		"draft_layout": draft_layout,
		"published_layout": published_layout,
		"default_layout": default_layout,
		"has_unpublished_changes": draft_layout != live_layout,
		"revision": get_revision(theme_context, page, rows),
	}


def read_layout_rows(theme_context, page, lock=False) -> dict:
	"""{theme: stored row} of the page across the theme chain, in one read. `lock` holds them all
	until the save commits."""
	return {row.theme: row for row in get_layout_rows_query(theme_context, page, lock).run(as_dict=True)}


def get_layout_rows_query(theme_context, page, lock):
	"""Every save locks its chain in name order, so two saves never wait on each other in a cycle."""
	table = frappe.qb.DocType("Theme Layout")
	query = (
		frappe.qb.from_(table)
		.select(table.name, table.theme, table.draft_layout, table.published_layout)
		.where(table.theme.isin(theme_context["names"]) & (table.page == page))
		.orderby(table.name)
	)
	return query.for_update() if lock else query


def get_snapshot_layout(theme_context, page, rows, theme_names):
	published = {name: parse_layout((rows.get(name) or {}).get("published_layout")) for name in theme_names}
	return resolve_inherited_layout(theme_names, theme_context["dirs"], page, published)


def get_revision(theme_context, page, rows) -> str:
	"""Changes with every stored change to the page or to a layout it inherits, so a save can tell the
	editor saw the latest."""
	saved = rows.get(theme_context["theme_name"]) or frappe._dict()
	parents = [(rows.get(name) or frappe._dict()).published_layout for name in theme_context["names"][1:]]
	parts = [
		saved.draft_layout or "",
		saved.published_layout or "",
		*(layout or "" for layout in parents),
		frappe.as_json(get_theme_json(theme_context["dirs"], f"layouts/{page}.json")),
	]
	return sha256_hash("\0".join(parts))[:20]


def check_revision(theme_context, page, rows, revision):
	if revision != get_revision(theme_context, page, rows):
		frappe.throw(
			_("This page changed elsewhere. Reload to continue."),
			frappe.TimestampMismatchError,
			title=_("Page changed"),
		)


@frappe.whitelist()
def get_editor(theme: str, page: str = "index"):
	theme_context = get_editable_theme_context(theme)
	validate_page(theme_context, page)
	schemas = get_section_schemas(theme_context["dirs"])
	layout_state = build_layout_state(theme_context, page)
	layouts = [layout_state[key] for key in ("draft_layout", "published_layout", "default_layout")]

	return {
		"theme": theme,
		"theme_type": theme_context["theme_type"],
		"live": theme == resolve_active_theme(),
		"live_theme": resolve_active_theme(),
		"pages": get_pages(theme_context["dirs"]),
		"section_schemas": schemas,
		"image_urls": get_theme_image_urls(theme_context, schemas, layouts),
		"settings": build_theme_settings(theme),
		"has_preview_entries": page in PREVIEW_ENTRY_PAGES,
		**layout_state,
	}


@frappe.whitelist()
def get_preview_entries(
	theme: str, page: str, search: str | None = None, start: int = 0, selected: str | None = None
):
	validate_page(get_editable_theme_context(theme), page)

	return {**list_entries(page, search, start), "current": resolve_entry(page, selected)}


def save_draft_layout(theme_context, page, layout, revision):
	layout = frappe.parse_json(layout)
	if layout is None:
		frappe.throw(_("A layout is required."))

	# Lock the page and every parent before reading any of them.
	rows = read_layout_rows(theme_context, page, lock=True)
	# The editor sends its whole layout, so a save over a change it never saw would undo that change.
	check_revision(theme_context, page, rows, revision)
	saved = rows.get(theme_context["theme_name"])
	theme_layout = (
		frappe.get_doc("Theme Layout", saved.name, for_update=True)
		if saved
		else frappe.new_doc("Theme Layout", theme=theme_context["theme_name"], page=page)
	)
	theme_layout.draft_layout = frappe.as_json(layout)
	theme_layout.save()
	return theme_layout


@frappe.whitelist(methods=["POST"])
def save_draft(theme: str, page: str, layout: str | dict, revision: str):
	theme_context = get_editable_theme_context(theme)
	validate_page(theme_context, page)

	save_draft_layout(theme_context, page, layout, revision)
	return build_layout_state(theme_context, page)


@frappe.whitelist(methods=["POST"])
def publish(theme: str, page: str, layout: str | dict, revision: str):
	theme_context = get_editable_theme_context(theme)
	validate_page(theme_context, page)

	save_draft_layout(theme_context, page, layout, revision).publish()
	telemetry.capture("theme_edited", {"theme": telemetry.get_theme(theme)}, interval="1d")
	return build_layout_state(theme_context, page)


def publish_saved_draft(theme_context, page):
	if build_layout_state(theme_context, page)["has_unpublished_changes"]:
		name = get_theme_layout_name(theme_context["theme_name"], page)
		frappe.get_doc("Theme Layout", name, for_update=True).publish()


def publish_saved_drafts(theme):
	theme_context = get_editable_theme_context(theme)
	pages = frappe.get_all(
		"Theme Layout",
		filters={
			"theme": theme,
			"page": ("in", get_pages(theme_context["dirs"])),
			"draft_layout": ("is", "set"),
		},
		pluck="page",
		order_by="name",
	)
	for page in pages:
		publish_saved_draft(theme_context, page)


@frappe.whitelist(methods=["POST"])
def make_live(theme: str):
	if frappe.db.get_value("Shop Theme", theme, "theme_type") == "Sections":
		publish_saved_drafts(theme)
	return activate_theme(theme)


def detect_image_extension(content):
	if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
		return "webp"
	if content.startswith(b"\x89PNG"):
		return "png"
	if content.startswith(b"\xff\xd8\xff"):
		return "jpg"
	return None


@frappe.whitelist(methods=["POST"])
def save_thumbnail(theme: str, image: str, scheme: str = "light"):
	get_editable_theme_context(theme)
	if scheme not in THUMBNAIL_FIELDS:
		frappe.throw(_("A thumbnail is either for light or for dark mode."))
	fieldname = THUMBNAIL_FIELDS[scheme]

	content = decode_file_content(image)
	extension = detect_image_extension(content)
	if not extension:
		frappe.throw(_("A thumbnail must be a WebP, PNG or JPEG image."))
	if len(content) > MAX_THUMBNAIL_BYTES:
		frappe.throw(_("A thumbnail must be smaller than 2 MB."))

	previous_files = frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": "Shop Theme",
			"attached_to_name": theme,
			"attached_to_field": fieldname,
		},
		pluck="name",
	)

	thumbnail = frappe.get_doc(
		doctype="File",
		file_name=f"{frappe.scrub(theme)}-{fieldname}-{frappe.generate_hash(length=8)}.{extension}",
		content=content,
		is_private=0,
		attached_to_doctype="Shop Theme",
		attached_to_name=theme,
		attached_to_field=fieldname,
	).insert()

	frappe.db.set_value("Shop Theme", theme, fieldname, thumbnail.file_url, update_modified=False)

	for file_name in previous_files:
		frappe.delete_doc("File", file_name, ignore_permissions=True)

	return thumbnail.file_url


@frappe.whitelist(methods=["POST"])
def discard(theme: str, page: str):
	theme_context = get_editable_theme_context(theme)
	validate_page(theme_context, page)

	name = get_theme_layout_name(theme, page)
	if name:
		theme_layout = frappe.get_doc("Theme Layout", name)
		published_layout = parse_layout(theme_layout.published_layout)
		if is_overlay(published_layout):
			# No draft: the editor then shows the live page, translations laid over it.
			theme_layout.draft_layout = None
		else:
			theme_layout.draft_layout = theme_layout.published_layout or frappe.as_json(
				get_parent_layout(theme_context, page)
			)
		theme_layout.save()

	return build_layout_state(theme_context, page)
