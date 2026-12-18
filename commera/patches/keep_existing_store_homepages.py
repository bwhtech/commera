import frappe

from commera.shop_themes.doctype.shop_theme.shop_theme import build_theme_context
from commera.shop_themes.section_text import apply_overlays, is_overlay
from commera.shop_themes.sections import get_section_schema
from commera.storefront_cache import bump_theme

THEME = "Commera Standard"
PREVIOUS_DEFAULTS = {
	"hero": {
		"badge": "Autumn / Winter 2026",
		"heading": "Clothes made to be lived in.",
		"text": "Linen, wool and cotton in quiet colours. Cut to last more than one season.",
		"primary_label": "Shop the edit",
		"secondary_label": "Lookbook",
	},
	"image_with_text": {
		"image": "images/about-pic1.webp",
		"badge": "Our process",
		"heading": "“We make fewer things, and we make them slowly.”",
		"text": "Every piece is cut and sewn in small runs in Jaipur and Tiruppur.",
		"button_label": "Read the journal",
	},
	"newsletter": {
		"heading": "Letters from the studio",
		"text": "New pieces and long reads, once a month.",
	},
}


def execute():
	"""Save the old Commera Standard homepage and section text on stores that already show them.
	A fresh install marks patches as done without running them, so it gets the new defaults."""
	if not frappe.db.exists("Shop Theme", THEME):
		return

	save_previous_texts()
	save_previous_homepage()
	bump_theme()


def save_previous_texts():
	standard_dirs = build_theme_context(THEME)["dirs"]
	theme_contexts = {}
	for row in frappe.get_all(
		"Theme Layout", fields=["name", "theme", "page", "draft_layout", "published_layout"]
	):
		if row.theme not in theme_contexts:
			theme_contexts[row.theme] = build_theme_context(row.theme)
		theme_context = theme_contexts[row.theme]
		if THEME not in theme_context["names"]:
			continue

		changes = {}
		for fieldname in ("draft_layout", "published_layout"):
			layout = frappe.parse_json(row[fieldname]) if row[fieldname] else None
			if layout and add_previous_defaults(layout, theme_context["dirs"], standard_dirs):
				changes[fieldname] = frappe.as_json(layout)
		if changes:
			frappe.db.set_value("Theme Layout", row.name, changes)


def add_previous_defaults(layout, theme_dirs, standard_dirs) -> bool:
	"""Write the old default into each setting the merchant never set. True when the layout changed."""
	changed = False
	for section in layout.get("sections") or []:
		section_type = section.get("type")
		defaults = PREVIOUS_DEFAULTS.get(section_type)
		# A child theme's own section of the same name never showed these defaults.
		if not defaults or get_section_schema(theme_dirs, section_type) != get_section_schema(
			standard_dirs, section_type
		):
			continue
		settings = section.get("settings") or {}
		missing = {key: value for key, value in defaults.items() if key not in settings}
		if missing:
			section["settings"] = {**settings, **missing}
			changed = True
	return changed


def save_previous_homepage():
	saved = frappe.db.get_value(
		"Theme Layout", {"theme": THEME, "page": "index"}, ["name", "published_layout"], as_dict=True
	)
	published_layout = frappe.parse_json(saved.published_layout) if saved and saved.published_layout else None
	if published_layout and not is_overlay(published_layout):
		return

	theme_dirs = build_theme_context(THEME)["dirs"]
	layout = get_previous_homepage()
	add_previous_defaults(layout, theme_dirs, theme_dirs)
	if published_layout:
		# Translations saved over the default homepage.
		layout = apply_overlays(theme_dirs, layout, [published_layout])

	if saved:
		frappe.db.set_value("Theme Layout", saved.name, "published_layout", frappe.as_json(layout))
		return
	frappe.get_doc(
		doctype="Theme Layout", theme=THEME, page="index", published_layout=frappe.as_json(layout)
	).insert(ignore_permissions=True)


def get_previous_homepage() -> dict:
	return {
		"sections": [
			make_entry(
				"hero",
				"hero",
				blocks=[
					make_entry("slide-1", "slide", image="images/banner-banner-media2.webp"),
					make_entry("slide-2", "slide", image="images/collection-3.webp"),
					make_entry("slide-3", "slide", image="images/about-pic3.webp"),
				],
			),
			make_entry("new-arrivals", "featured_products", blocks=[], source="newest"),
			make_entry(
				"collections",
				"collection_tiles",
				blocks=[
					make_entry("tile-1", "tile", title="Women", image="images/about-pic3.webp"),
					make_entry("tile-2", "tile", title="Men", image="images/collection-2.webp"),
					make_entry("tile-3", "tile", title="Basics", image="images/files-2.webp"),
				],
			),
			make_entry("our-process", "image_with_text", blocks=[]),
			make_entry("newsletter", "newsletter", blocks=[]),
		]
	}


def make_entry(entry_id, entry_type, blocks=None, **settings) -> dict:
	entry = {"id": entry_id, "type": entry_type, "settings": settings}
	if blocks is not None:
		entry.update(hidden=False, blocks=blocks)
	return entry
