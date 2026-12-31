import frappe

from commera.shop_themes.doctype.shop_theme.shop_theme import BASE_THEME, clear_theme_cache
from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import clear_settings_cache
from commera.storefront.cache import bump_theme

REMOVED_THEME = "Shop Default Theme"
REMOVED_SETTINGS = "Shop Default Theme Settings"
REPLACEMENT_THEME = "Commera Standard"
SETTINGS_TABLES = ("Landing Page Hero Banner", "Website Slideshow Item", "Recommended Variant")
BACKUP_FILE = "shop-default-theme-backup.json"


def execute():
	"""Move stores off Shop Default Theme and delete its records. Safe to re-run."""
	save_backup()
	switch_active_theme()
	repoint_themes()
	delete_theme()
	delete_settings()

	clear_theme_cache()
	clear_settings_cache()
	bump_theme()


def save_backup() -> None:
	"""Keep the merchant's homepage content in a private file before it is deleted."""
	singles = frappe.qb.Table("tabSingles")
	backup = {
		"settings": (
			frappe.qb.from_(singles)
			.select(singles.field, singles.value)
			.where(singles.doctype == REMOVED_SETTINGS)
			.run(as_dict=True)
		)
	}
	for doctype in SETTINGS_TABLES:
		backup[doctype] = frappe.get_all(doctype, filters={"parenttype": REMOVED_SETTINGS}, fields=["*"])
	if any(backup.values()):
		frappe.get_doc(
			doctype="File", file_name=BACKUP_FILE, is_private=1, content=frappe.as_json(backup)
		).insert(ignore_permissions=True)


def switch_active_theme() -> None:
	if frappe.db.get_single_value("Shop Theme Settings", "active_theme") == REMOVED_THEME:
		frappe.db.set_single_value("Shop Theme Settings", "active_theme", REPLACEMENT_THEME)


def repoint_themes() -> None:
	"""A child theme keeps the Classic pages: it inherits from Shop Base Theme instead."""
	frappe.db.set_value("Shop Theme", {"parent_theme": REMOVED_THEME}, "parent_theme", BASE_THEME)
	frappe.db.set_value("Shop Theme", {"theme_settings": REMOVED_SETTINGS}, "theme_settings", None)


def delete_theme() -> None:
	frappe.db.delete("Theme Layout", {"theme": REMOVED_THEME})
	if frappe.db.exists("Shop Theme", REMOVED_THEME):
		# Mark standard before delete so ShopTheme.on_trash never touches app folders in developer mode.
		frappe.db.set_value("Shop Theme", REMOVED_THEME, "is_standard", 1, update_modified=False)
		frappe.delete_doc("Shop Theme", REMOVED_THEME, force=True, ignore_permissions=True)


def delete_settings() -> None:
	for doctype in SETTINGS_TABLES:
		frappe.db.delete(doctype, {"parenttype": REMOVED_SETTINGS})
	frappe.db.delete("Singles", {"doctype": REMOVED_SETTINGS})
	for doctype in ("Sidebar Item", "Workspace Sidebar Item"):
		if frappe.db.table_exists(doctype):
			frappe.db.delete(doctype, {"link_to": REMOVED_SETTINGS})

	# In developer mode, Frappe deletes a DocType's app folder unless a migration is running.
	previous_in_migrate = frappe.flags.in_migrate
	frappe.flags.in_migrate = True
	try:
		frappe.delete_doc(
			"DocType", REMOVED_SETTINGS, force=True, ignore_permissions=True, ignore_missing=True
		)
	finally:
		frappe.flags.in_migrate = previous_in_migrate
