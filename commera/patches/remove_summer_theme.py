import frappe
from pypika.functions import Replace

from commera.shop_themes.doctype.shop_theme.shop_theme import (
	build_theme_context,
	clear_theme_cache,
	get_theme_names,
)
from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import clear_settings_cache
from commera.shop_themes.sections import get_section_schema
from commera.storefront_cache import bump_theme

REMOVED_THEMES = ("Summer Theme", "Pixio Theme")
FALLBACK_THEME = "Commera Standard"
REMOVED_SETTINGS_DOCTYPES = ("Summer Theme Settings", "Pixio Theme Settings")
REMOVED_CHILD_DOCTYPES = (
	"Summer Hero Slide",
	"Summer Promo Banner",
	"Pixio Hero Slide",
	"Pixio Promo Banner",
)
REMOVED_DOCTYPES = (*REMOVED_SETTINGS_DOCTYPES, *REMOVED_CHILD_DOCTYPES)
ORPHAN_CHILD_TABLES = ("Website Slideshow Item", "Recommended Variant")
OLD_IMAGE_PREFIXES = (
	"/assets/commera/themes/summer_theme/images/",
	"/assets/commera/themes/pixio_theme/images/",
)
NEW_IMAGE_PREFIX = "/assets/commera/images/demo/fashion/"
IMAGE_COLUMNS = (
	("Item", "image"),
	("Style Attribute Variant", "og_image"),
	("Website Slideshow Item", "image"),
)
BACKUP_FILE = "summer-theme-backup.json"
SIDEBAR_ITEM_DOCTYPES = ("Sidebar Item", "Workspace Sidebar Item")


def execute():
	"""Remove Summer Theme (and legacy Pixio Theme) data and repoint demo assets. Safe to re-run."""
	child_themes = get_child_themes()
	save_backup(child_themes)
	switch_active_theme()
	repoint_themes()
	delete_theme_layouts()
	delete_unusable_layouts(child_themes)
	delete_shop_themes()
	cleanup_removed_doctypes()
	drop_removed_tables()
	repoint_demo_images()
	delete_sidebar_links()

	clear_theme_cache()
	clear_settings_cache()
	bump_theme()


def get_fallback_theme() -> str | None:
	if frappe.db.table_exists("Shop Theme") and frappe.db.exists("Shop Theme", FALLBACK_THEME):
		return FALLBACK_THEME
	return None


def get_child_themes() -> list[str]:
	"""Every theme that inherits from a removed one, directly or through another theme."""
	if not frappe.db.table_exists("Shop Theme"):
		return []
	themes = frappe.get_all("Shop Theme", filters={"name": ("not in", REMOVED_THEMES)}, pluck="name")
	return [theme for theme in themes if not set(REMOVED_THEMES).isdisjoint(get_theme_names(theme))]


def save_backup(child_themes: list[str]) -> None:
	"""Keep the merchant's Summer homepage and settings in a private file before they are deleted."""
	backup = {
		"theme_layouts": get_layouts([*REMOVED_THEMES, *child_themes]),
		"settings": get_removed_settings(),
		"child_rows": get_removed_child_rows(),
	}
	if not any(backup.values()):
		return
	frappe.get_doc(
		doctype="File", file_name=BACKUP_FILE, is_private=1, content=frappe.as_json(backup)
	).insert(ignore_permissions=True)


def get_layouts(themes: list[str]) -> list[dict]:
	if not themes or not frappe.db.table_exists("Theme Layout"):
		return []
	return frappe.get_all(
		"Theme Layout",
		filters={"theme": ("in", themes)},
		fields=["name", "theme", "page", "draft_layout", "published_layout"],
	)


def get_removed_settings() -> list[dict]:
	singles = frappe.qb.Table("tabSingles")
	return (
		frappe.qb.from_(singles)
		.select(singles.doctype, singles.field, singles.value)
		.where(singles.doctype.isin(REMOVED_SETTINGS_DOCTYPES))
		.run(as_dict=True)
	)


def get_removed_child_rows() -> dict[str, list[dict]]:
	rows = {}
	for doctype in (*REMOVED_CHILD_DOCTYPES, *ORPHAN_CHILD_TABLES):
		if not frappe.db.table_exists(doctype):
			continue
		table = frappe.qb.DocType(doctype)
		rows[doctype] = (
			frappe.qb.from_(table)
			.select("*")
			.where(table.parenttype.isin(REMOVED_SETTINGS_DOCTYPES))
			.run(as_dict=True)
		)
	return {doctype: saved for doctype, saved in rows.items() if saved}


def switch_active_theme() -> None:
	if not frappe.db.exists("DocType", "Shop Theme Settings"):
		return
	active_theme = frappe.db.get_single_value("Shop Theme Settings", "active_theme")
	if active_theme in REMOVED_THEMES:
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", get_fallback_theme())


def repoint_themes() -> None:
	if not frappe.db.table_exists("Shop Theme"):
		return
	shop_theme = frappe.qb.DocType("Shop Theme")
	replacement = get_fallback_theme()
	(
		frappe.qb.update(shop_theme)
		.set(shop_theme.parent_theme, replacement)
		.where(shop_theme.parent_theme.isin(REMOVED_THEMES) & shop_theme.name.notin(REMOVED_THEMES))
		.run()
	)
	(
		frappe.qb.update(shop_theme)
		.set(shop_theme.theme_settings, None)
		.where(shop_theme.theme_settings.isin(REMOVED_SETTINGS_DOCTYPES))
		.run()
	)


def delete_theme_layouts() -> None:
	if frappe.db.table_exists("Theme Layout"):
		frappe.db.delete("Theme Layout", {"theme": ("in", REMOVED_THEMES)})


def delete_unusable_layouts(child_themes: list[str]) -> None:
	"""Drop a child theme's layout that uses a section only Summer had, so the page shows the parent's
	layout. Left in place, the section renders blank and the theme editor refuses every save."""
	theme_dirs = {}
	for row in get_layouts(child_themes):
		if row.theme not in theme_dirs:
			theme_dirs[row.theme] = build_theme_context(row.theme)["dirs"]
		layouts = [frappe.parse_json(value) for value in (row.draft_layout, row.published_layout) if value]
		section_types = {section["type"] for layout in layouts for section in layout.get("sections") or []}
		if any(not get_section_schema(theme_dirs[row.theme], name) for name in section_types):
			frappe.db.delete("Theme Layout", {"name": row.name})


def delete_shop_themes() -> None:
	if not frappe.db.table_exists("Shop Theme"):
		return
	for theme in REMOVED_THEMES:
		if not frappe.db.exists("Shop Theme", theme):
			continue
		# Mark standard before delete so ShopTheme.on_trash never touches app folders in developer mode.
		frappe.db.set_value("Shop Theme", theme, "is_standard", 1, update_modified=False)
		frappe.delete_doc("Shop Theme", theme, force=True, ignore_permissions=True, ignore_missing=True)


def cleanup_removed_doctypes() -> None:
	for child_doctype in ORPHAN_CHILD_TABLES:
		if frappe.db.table_exists(child_doctype):
			frappe.db.delete(child_doctype, {"parenttype": ("in", REMOVED_SETTINGS_DOCTYPES)})

	singles = frappe.qb.Table("tabSingles")
	frappe.qb.from_(singles).delete().where(singles.doctype.isin(REMOVED_SETTINGS_DOCTYPES)).run()

	if frappe.db.table_exists("DocType Link"):
		frappe.db.delete("DocType Link", {"link_doctype": ("in", REMOVED_DOCTYPES)})
		frappe.db.delete("DocType Link", {"parent": ("in", REMOVED_DOCTYPES)})

	# Keep in_migrate set during DocType deletion so Frappe never deletes app folders in developer mode.
	previous_in_migrate = frappe.flags.in_migrate
	frappe.flags.in_migrate = True
	try:
		for doctype in REMOVED_DOCTYPES:
			if frappe.db.exists("DocType", doctype):
				frappe.delete_doc(
					"DocType", doctype, force=True, ignore_permissions=True, ignore_missing=True
				)
	finally:
		frappe.flags.in_migrate = previous_in_migrate


def drop_removed_tables() -> None:
	for doctype in REMOVED_CHILD_DOCTYPES:
		if frappe.db.table_exists(doctype):
			frappe.db.sql_ddl(frappe.qb.drop_table(frappe.qb.DocType(doctype)).if_exists().get_sql())


def repoint_demo_images() -> None:
	for doctype, fieldname in IMAGE_COLUMNS:
		if not frappe.db.table_exists(doctype) or not frappe.db.has_column(doctype, fieldname):
			continue
		table = frappe.qb.DocType(doctype)
		column = table[fieldname]
		for old_prefix in OLD_IMAGE_PREFIXES:
			pattern = old_prefix.replace("_", r"\_") + "%"
			(
				frappe.qb.update(table)
				.set(column, Replace(column, old_prefix, NEW_IMAGE_PREFIX))
				.where(column.like(pattern))
				.run()
			)


def delete_sidebar_links() -> None:
	for sidebar_doctype in SIDEBAR_ITEM_DOCTYPES:
		if frappe.db.table_exists(sidebar_doctype):
			frappe.db.delete(sidebar_doctype, {"link_to": ("in", REMOVED_SETTINGS_DOCTYPES)})
