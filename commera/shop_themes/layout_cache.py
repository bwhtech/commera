"""Published Theme Layouts, cached under a SHA-256 of the rows' content.
Imports and writes that keep `modified` still change the key, so a key never maps to other content."""

import hashlib
from collections import OrderedDict

import frappe
from frappe.query_builder import CustomFunction

KEY_PREFIX = "commera:theme_layout:"
# Keys of replaced versions are never computed again, so they only need to expire.
EXPIRES_IN_SEC = 60 * 60
L1_LAYOUT_MAX_ENTRIES = 256
Sha2 = CustomFunction("SHA2", ["value", "length"])

# Content-addressed L1 RAM cache: (site, sha256_key) -> parsed layouts dict.
_l1_layouts: OrderedDict[tuple[str, str], dict] = OrderedDict()


def clear_layout_l1_cache() -> None:
	_l1_layouts.clear()


def _use_l1_layouts() -> bool:
	return not frappe.flags.in_test or bool(frappe.flags.get("enable_storefront_cache_in_test"))


def _l1_layout_get(key: str) -> dict | None:
	if not _use_l1_layouts():
		return None
	full_key = (getattr(frappe.local, "site", "") or "", key)
	entry = _l1_layouts.get(full_key)
	if entry is not None:
		_l1_layouts.move_to_end(full_key)
	return entry


def _l1_layout_set(key: str, layouts: dict) -> None:
	if not _use_l1_layouts():
		return
	full_key = (getattr(frappe.local, "site", "") or "", key)
	_l1_layouts[full_key] = layouts
	_l1_layouts.move_to_end(full_key)
	while len(_l1_layouts) > L1_LAYOUT_MAX_ENTRIES:
		_l1_layouts.popitem(last=False)


def _get_req_cache() -> dict | None:
	if frappe.flags.in_test:
		return None
	req_cache = getattr(frappe.local, "commera_published_layouts_cache", None)
	if req_cache is None:
		req_cache = frappe.local.commera_published_layouts_cache = {}
	return req_cache


def preload_published_layouts(theme_names, pages) -> None:
	"""Batch-preload multiple layout pages in one SHA2 version query to avoid per-group round-trips."""
	req_cache = _get_req_cache()
	if req_cache is None or not theme_names or not pages:
		return
	theme_tuple = tuple(theme_names)
	missing_pages = [page for page in dict.fromkeys(pages) if (theme_tuple, page) not in req_cache]
	if not missing_pages:
		return

	layout = frappe.qb.DocType("Theme Layout")
	version_rows = (
		frappe.qb.from_(layout)
		.select(layout.page, layout.name, Sha2(layout.published_layout, 256).as_("fingerprint"))
		.where(layout.theme.isin(list(theme_tuple)))
		.where(layout.page.isin(missing_pages))
		.orderby(layout.name)
		.run(as_dict=True)
	)
	versions_by_page: dict[str, list] = {page: [] for page in missing_pages}
	for row in version_rows:
		if row.page in versions_by_page:
			versions_by_page[row.page].append(row)

	uncached_pages: list[str] = []
	for page in missing_pages:
		key = get_cache_key(theme_tuple, page, versions_by_page[page])
		layouts = _l1_layout_get(key)
		if layouts is None:
			layouts = frappe.cache.get_value(key)
			if layouts is not None:
				_l1_layout_set(key, layouts)
		if layouts is not None:
			req_cache[(theme_tuple, page)] = layouts
		else:
			uncached_pages.append(page)

	if not uncached_pages:
		return
	all_rows = frappe.get_all(
		"Theme Layout",
		filters={"theme": ("in", list(theme_tuple)), "page": ("in", uncached_pages)},
		fields=["name", "theme", "page", "published_layout"],
		order_by="name",
	)
	rows_by_page: dict[str, list] = {page: [] for page in uncached_pages}
	for row in all_rows:
		if row.page in rows_by_page:
			rows_by_page[row.page].append(row)
	for page in uncached_pages:
		rows = rows_by_page[page]
		layouts = parse_layouts(theme_tuple, rows)
		key = get_cache_key(theme_tuple, page, get_versions(rows))
		_l1_layout_set(key, layouts)
		frappe.cache.set_value(key, layouts, expires_in_sec=EXPIRES_IN_SEC)
		req_cache[(theme_tuple, page)] = layouts


def get_published_layouts(theme_names, page) -> dict:
	"""{theme: its parsed published layout, or None}, from the cache when this content is in it."""
	req_cache = _get_req_cache()
	req_key = (tuple(theme_names), page)
	if req_cache is not None and req_key in req_cache:
		return req_cache[req_key]
	key = get_cache_key(theme_names, page, read_versions(theme_names, page))
	if (layouts := _l1_layout_get(key)) is not None:
		if req_cache is not None:
			req_cache[req_key] = layouts
		return layouts
	if (layouts := frappe.cache.get_value(key)) is not None:
		_l1_layout_set(key, layouts)
		if req_cache is not None:
			req_cache[req_key] = layouts
		return layouts
	rows = read_rows(theme_names, page)
	layouts = parse_layouts(theme_names, rows)
	computed_key = get_cache_key(theme_names, page, get_versions(rows))
	_l1_layout_set(computed_key, layouts)
	frappe.cache.set_value(computed_key, layouts, expires_in_sec=EXPIRES_IN_SEC)
	if req_cache is not None:
		req_cache[req_key] = layouts
	return layouts


def read_versions(theme_names, page) -> list[dict]:
	"""Each row's name and the SHA-256 of its published layout, without reading the layout."""
	layout = frappe.qb.DocType("Theme Layout")
	return (
		frappe.qb.from_(layout)
		.select(layout.name, Sha2(layout.published_layout, 256).as_("fingerprint"))
		.where(layout.theme.isin(list(theme_names)))
		.where(layout.page == page)
		.orderby(layout.name)
		.run(as_dict=True)
	)


def read_rows(theme_names, page) -> list[dict]:
	return frappe.get_all(
		"Theme Layout",
		filters={"theme": ("in", theme_names), "page": page},
		fields=["name", "theme", "published_layout"],
		order_by="name",
	)


def get_versions(rows) -> list[dict]:
	"""The versions read_versions gives for these rows: SHA2 hashes the same UTF-8 bytes."""
	return [frappe._dict(name=row.name, fingerprint=get_fingerprint(row.published_layout)) for row in rows]


def parse_layouts(theme_names, rows) -> dict:
	stored = {row.theme: row.published_layout for row in rows}
	return {name: frappe.parse_json(stored[name]) if stored.get(name) else None for name in theme_names}


def get_cache_key(theme_names, page, versions) -> str:
	"""set_value and get_value scope the key to the site."""
	fingerprints = [[row.name, row.fingerprint] for row in versions]
	version = frappe.as_json([page, list(theme_names), fingerprints])
	return KEY_PREFIX + hashlib.sha256(version.encode()).hexdigest()


def get_fingerprint(published_layout) -> str | None:
	if published_layout is None:
		return None
	return hashlib.sha256(published_layout.encode()).hexdigest()
