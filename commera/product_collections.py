"""A product's collections are its Collection Product rows. Item.item_group is its category (accounting
only), and the old Product Collection rows follow the collections that mirror an Item Group."""

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.utils import create_batch, cstr, now
from frappe.utils.nestedset import get_root_of
from pypika.terms import ExistsCriterion

from commera.utils import IN_CLAUSE_CHUNK_SIZE

PRODUCT_COLLECTION = "Product Collection"
COLLECTIONS_FIELD = "custom_collections"
STORE_COLLECTIONS = "Store Collections"
FIRST_COLLECTIONS = {
	"Fashion": "Clothing",
	"Beauty": "Skin Care",
	"Home": "Home Decor",
	"Food": "Pantry",
	"Electronics": "Gadgets",
}
DEFAULT_FIRST_COLLECTION = "All Products"
CATEGORY = "Ecommerce Category"
# The collections tree; menu entries (show_in_menu=1) belong to the menu editor.
COLLECTION_FILTERS = {"show_in_menu": 0}
COLLECTION_PRODUCT = "Collection Product"
COLLECTION_PRODUCT_FIELDS = [
	"name",
	"creation",
	"modified",
	"owner",
	"modified_by",
	"idx",
	"parent",
	"parentfield",
	"parenttype",
	"product",
]


def sync_collections(doc, method=None):
	"""Item validate: dedupe the rows and check new ones. item_group is left as it is."""
	if not doc.meta.has_field(COLLECTIONS_FIELD):
		return
	if not doc.has_variants and not frappe.db.exists(
		"Style Attribute Configurator", {"item_template": doc.name}
	):
		return

	collections = [row.item_group for row in doc.get(COLLECTIONS_FIELD)]
	collections = list(dict.fromkeys(collection for collection in collections if collection))
	if not collections:
		return

	check_new_collections(doc, collections)
	if collections != [row.item_group for row in doc.get(COLLECTIONS_FIELD)]:
		doc.set(COLLECTIONS_FIELD, [{"item_group": collection} for collection in collections])
	# A reordered row keeps its old idx, and idx is the order every reader loads rows in.
	for idx, row in enumerate(doc.get(COLLECTIONS_FIELD), start=1):
		row.idx = idx

	if configurator := frappe.db.get_value("Style Attribute Configurator", {"item_template": doc.name}):
		sync_mirrored_categories(configurator, collections)


def check_new_collections(doc, collections):
	"""Only what this save adds must be a leaf: an older product may sit in a parent group."""
	from commera.api.admin.catalog import get_category

	previous = doc.get_doc_before_save()
	known = set()
	if previous:
		known = {previous.item_group, *(row.item_group for row in previous.get(COLLECTIONS_FIELD))}
	for collection in collections:
		if collection not in known:
			get_category(collection)


def set_collections(item, collections):
	"""Give a product exactly these collections, the first being the primary."""
	item.set(COLLECTIONS_FIELD, [{"item_group": collection} for collection in collections])
	item.item_group = collections[0]


def get_product_collections(item_templates) -> dict[str, list[str]]:
	"""Each product's collections in order, primary first."""
	collections = {}
	for chunk in create_batch(list(item_templates), IN_CLAUSE_CHUNK_SIZE):
		for row in frappe.get_all(
			PRODUCT_COLLECTION,
			filters={"parenttype": "Item", "parentfield": COLLECTIONS_FIELD, "parent": ("in", chunk)},
			fields=["parent", "item_group"],
			order_by="idx asc",
		):
			collections.setdefault(row.parent, []).append(row.item_group)
	return collections


def get_item_collections(item_code) -> tuple[str, ...]:
	"""Every collection an Item (template or size) sits in. A size inherits its template's."""
	item = frappe.get_cached_value("Item", item_code, ["item_group", "variant_of"], as_dict=True)
	if not item:
		return ()
	template = item.variant_of or item_code
	return tuple(dict.fromkeys([item.item_group, *get_product_collections([template]).get(template, [])]))


def products_in(collections):
	"""Subquery: the products with a row in any of `collections`."""
	row = DocType(PRODUCT_COLLECTION)
	return (
		frappe.qb.from_(row)
		.select(row.parent)
		.where((row.parenttype == "Item") & (row.parentfield == COLLECTIONS_FIELD))
		.where(row.item_group.isin(collections))
	)


def variant_in_collections(variant, collections):
	"""Criterion: a Style Attribute Variant page whose product sits in any of `collections`."""
	# The page's own item_group still counts: the Item Group Map can file a page apart from its product.
	return variant.item_group.isin(collections) | variant.item_style.isin(products_in(collections))


def add_store_collections_parent() -> str:
	if not frappe.db.exists("Item Group", STORE_COLLECTIONS):
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": STORE_COLLECTIONS,
				"parent_item_group": get_root_of("Item Group"),
				"is_group": 1,
			}
		).insert(ignore_permissions=True)
	return STORE_COLLECTIONS


def add_first_collection(category: str | None = None):
	parent = add_store_collections_parent()
	lft, rgt = frappe.db.get_value("Item Group", parent, ["lft", "rgt"])
	if rgt - lft > 1:
		return
	title = FIRST_COLLECTIONS.get(category or "", DEFAULT_FIRST_COLLECTION)
	if frappe.db.exists("Item Group", title):
		return
	collection = frappe.new_doc("Item Group")
	collection.item_group_name = title
	collection.parent_item_group = parent
	collection.custom_displayname = title
	collection.insert(ignore_permissions=True)


def add_to_store_collections(item_groups):
	parent = add_store_collections_parent()
	for name in get_branches_outside_store_collections(item_groups):
		branch = frappe.get_doc("Item Group", name)
		branch.parent_item_group = parent
		branch.save()


def get_branches_outside_store_collections(item_groups) -> list[str]:
	parent_by_group = dict(frappe.get_all("Item Group", fields=["name", "parent_item_group"], as_list=True))
	fixed = {get_root_of("Item Group"), STORE_COLLECTIONS, *get_seeded_item_groups()}

	branches = []
	for item_group in dict.fromkeys(item_groups):
		if item_group not in parent_by_group or item_group in fixed:
			continue
		branch, parent = item_group, parent_by_group[item_group]
		while parent not in fixed and parent in parent_by_group:
			branch, parent = parent, parent_by_group[parent]
		if parent != STORE_COLLECTIONS and branch not in branches:
			branches.append(branch)
	return branches


def get_seeded_item_groups() -> list:
	from erpnext.setup.setup_wizard.operations.install_fixtures import get_preset_records

	country = frappe.db.get_single_value("System Settings", "country") or ""
	names = [
		record["item_group_name"]
		for record in get_preset_records(country)
		if record["doctype"] == "Item Group"
	]
	if not names:
		frappe.throw(_("ERPNext's preset collections could not be read."))
	return list({*names, *(_(name) for name in names)})


def is_product(item):
	configurator = DocType("Style Attribute Configurator")
	return ExistsCriterion(
		frappe.qb.from_(configurator).select(1).where(configurator.item_template == item.name)
	)


def get_category_for_item_group(item_group) -> str | None:
	if category := frappe.db.get_value(CATEGORY, {"item_group": item_group}, "name"):
		return category
	group = frappe.db.get_value(
		"Item Group",
		item_group,
		["name", "parent_item_group", "is_group", "custom_displayname"],
		as_dict=True,
	)
	tree_tops = (STORE_COLLECTIONS, get_root_of("Item Group"))
	if not group or group.name in tree_tops:
		return None

	parent = None
	if group.parent_item_group and group.parent_item_group not in tree_tops:
		parent = get_category_for_item_group(group.parent_item_group)
		if parent and not frappe.db.get_value(CATEGORY, parent, "is_group"):
			frappe.db.set_value(CATEGORY, parent, "is_group", 1)

	category = frappe.new_doc(CATEGORY)
	category.category_name = group.name
	category.display_name = get_free_display_name(parent, group.custom_displayname or group.name, group.name)
	category.parent_ecommerce_category = parent
	category.is_group = group.is_group
	category.show_in_menu = 0
	category.item_group = group.name
	category.insert(ignore_permissions=True)
	return category.name


def get_free_display_name(parent, display_name, fallback):
	from commera.commera_ecommerce.doctype.ecommerce_category.ecommerce_category import root_filter

	taken = frappe.get_all(
		CATEGORY,
		filters={
			"parent_ecommerce_category": parent if parent else root_filter(),
			"display_name": display_name,
			"show_in_menu": 0,
		},
		limit=1,
	)
	return fallback if taken else display_name


def sync_mirrored_categories(product, item_groups):
	"""Only adds: the product's collections are its Collection Product rows, and the Item rows follow them."""
	categories = (get_category_for_item_group(group) for group in item_groups)
	add_collection_products({name: [product] for name in dict.fromkeys(categories) if name})


def add_collection_products(products_by_category):
	row = DocType(COLLECTION_PRODUCT)
	timestamp = now()
	values = []
	for categories in create_batch(list(products_by_category), IN_CLAUSE_CHUNK_SIZE):
		existing = (
			frappe.qb.from_(row)
			.select(row.parent, row.product, row.idx)
			.where((row.parenttype == CATEGORY) & row.parent.isin(categories))
		).run(as_dict=True)
		present = {(entry.parent, entry.product) for entry in existing}
		last_idx = {}
		for entry in existing:
			last_idx[entry.parent] = max(last_idx.get(entry.parent, 0), entry.idx or 0)

		for category in categories:
			idx = last_idx.get(category, 0)
			for product in dict.fromkeys(products_by_category[category]):
				if (category, product) in present:
					continue
				idx += 1
				values.append(
					(
						frappe.generate_hash(length=10),
						timestamp,
						timestamp,
						frappe.session.user,
						frappe.session.user,
						idx,
						category,
						"products",
						CATEGORY,
						product,
					)
				)
	if values:
		frappe.db.bulk_insert(COLLECTION_PRODUCT, fields=COLLECTION_PRODUCT_FIELDS, values=values)
		refresh_storefront_products({value[-1] for value in values})


def remove_collection_products(product, categories=None):
	row = DocType(COLLECTION_PRODUCT)
	query = frappe.qb.from_(row).delete().where((row.parenttype == CATEGORY) & (row.product == product))
	if categories is not None:
		query = query.where(row.parent.isin(categories))
	query.run()
	refresh_storefront_products([product])


def refresh_storefront_products(products):
	from commera.search.sync import enqueue_upsert_many
	from commera.storefront_cache import bump_catalog

	bump_catalog()
	frappe.local.commera_product_categories = None
	variants = []
	for chunk in create_batch(list(products), IN_CLAUSE_CHUNK_SIZE):
		variants += frappe.get_all(
			"Style Attribute Variant",
			filters={"configurator": ("in", chunk), "is_published": 1},
			pluck="name",
		)
	enqueue_upsert_many("Style Attribute Variant", variants)


def add_configurator_to_collections(doc, method=None):
	sync_mirrored_categories(doc.name, get_item_collections(doc.item_template))


def remove_configurator_from_collections(doc, method=None):
	remove_collection_products(doc.name)


def on_item_group_update(doc, method=None):
	if not frappe.db.has_column(CATEGORY, "item_group"):
		return
	if frappe.db.exists(CATEGORY, {"item_group": doc.name}):
		return
	if not doc.is_group and is_store_collection(doc.name):
		get_category_for_item_group(doc.name)


def on_item_group_trash(doc, method=None):
	if not frappe.db.has_column(CATEGORY, "item_group"):
		return
	for category in frappe.get_all(
		CATEGORY, filters={"item_group": doc.name}, fields=["name", "show_in_menu", "lft", "rgt"]
	):
		if not category.show_in_menu and category.rgt == category.lft + 1:
			frappe.delete_doc(CATEGORY, category.name, ignore_permissions=True)
		else:
			frappe.db.set_value(CATEGORY, category.name, "item_group", None)


def is_store_collection(item_group) -> bool:
	store = frappe.db.get_value("Item Group", STORE_COLLECTIONS, ["lft", "rgt"], as_dict=True)
	group = frappe.db.get_value("Item Group", item_group, ["lft", "rgt"], as_dict=True)
	return bool(store and group and store.lft < group.lft and group.rgt < store.rgt)


def get_product_configurators(item_templates) -> dict[str, str]:
	"""Each product's Style Attribute Configurator, keyed by its Item template."""
	return dict(
		frappe.get_all(
			"Style Attribute Configurator",
			filters={"item_template": ["in", list(item_templates)]},
			fields=["item_template", "name"],
			as_list=True,
		)
	)


def get_collections_by_product(configurators) -> dict[str, list[str]]:
	"""The collections each product sits in, in tree order."""
	row = DocType(COLLECTION_PRODUCT)
	category = DocType(CATEGORY)
	collections = {}
	for chunk in create_batch(list(configurators), IN_CLAUSE_CHUNK_SIZE):
		rows = (
			frappe.qb.from_(row)
			.join(category)
			.on(category.name == row.parent)
			.select(row.product, row.parent)
			.where((row.parenttype == CATEGORY) & row.product.isin(chunk))
			.where(category.show_in_menu == 0)
			.orderby(category.lft)
		).run(as_dict=True)
		for entry in rows:
			collections.setdefault(entry.product, []).append(entry.parent)
	return collections


def save_legacy_collections(item_templates):
	"""Keep Item.custom_collections equal to the product's collections that mirror a leaf Item Group,
	for the storefront that still reads them. Item.item_group is never touched."""
	configurators = get_product_configurators(item_templates)
	if not configurators:
		return
	template_by_configurator = {configurator: template for template, configurator in configurators.items()}

	row = DocType(COLLECTION_PRODUCT)
	category = DocType(CATEGORY)
	group = DocType("Item Group")
	wanted = {}
	for chunk in create_batch(list(template_by_configurator), IN_CLAUSE_CHUNK_SIZE):
		mirrored = (
			frappe.qb.from_(row)
			.join(category)
			.on(category.name == row.parent)
			.join(group)
			.on(group.name == category.item_group)
			.select(row.product, category.item_group)
			.where((row.parenttype == CATEGORY) & row.product.isin(chunk))
			.where(group.rgt == group.lft + 1)
			.orderby(category.lft)
		).run(as_dict=True)
		for entry in mirrored:
			wanted.setdefault(template_by_configurator[entry.product], []).append(entry.item_group)

	current = get_product_collections(configurators)
	changed = []
	for template in configurators:
		groups = wanted.get(template, [])
		kept = [name for name in current.get(template, []) if name in groups]
		rows = list(dict.fromkeys([*kept, *groups]))
		if rows != current.get(template, []):
			changed.append(template)
			set_legacy_rows(template, rows)

	if changed:
		from commera.api.admin.catalog import get_variant_names
		from commera.search.sync import enqueue_upsert_many
		from commera.storefront_cache import bump_catalog

		enqueue_upsert_many("Style Attribute Variant", get_variant_names(changed))
		bump_catalog()


def set_legacy_rows(item_template, item_groups):
	legacy = DocType(PRODUCT_COLLECTION)
	(
		frappe.qb.from_(legacy)
		.delete()
		.where(
			(legacy.parenttype == "Item")
			& (legacy.parentfield == COLLECTIONS_FIELD)
			& (legacy.parent == item_template)
		)
	).run()
	timestamp = now()
	values = [
		(
			frappe.generate_hash(length=10),
			timestamp,
			timestamp,
			frappe.session.user,
			frappe.session.user,
			idx,
			item_template,
			COLLECTIONS_FIELD,
			"Item",
			item_group,
		)
		for idx, item_group in enumerate(item_groups, start=1)
	]
	if values:
		frappe.db.bulk_insert(
			PRODUCT_COLLECTION, fields=[*COLLECTION_PRODUCT_FIELDS[:-1], "item_group"], values=values
		)


def get_collection_by_slug(slug) -> str | None:
	"""The enabled collection a `?category=` value names. Old links name a menu tab by name or source label."""
	slug = cstr(slug)
	if not slug:
		return None
	if name := frappe.db.get_value(CATEGORY, {"route_slug": slug, "enabled": 1}, "name"):
		return name
	from commera.shop_data import find_menu_root, get_storefront_menu

	root = find_menu_root(get_storefront_menu(), slug)
	return root["name"] if root else None


def get_collection_scope(category) -> list[str] | None:
	"""The categories a `?category=` listing narrows to. None for a menu tab that links no Item Group and
	holds no product: such a tab has always listed every product."""
	from commera.commera_ecommerce.doctype.ecommerce_category.ecommerce_category import (
		ITEM_GROUP_LINK_DOCTYPE,
	)

	names = get_collection_names([category])
	if not frappe.db.get_value(CATEGORY, category, "show_in_menu"):
		return names
	for doctype in (COLLECTION_PRODUCT, ITEM_GROUP_LINK_DOCTYPE):
		if frappe.get_all(doctype, filters={"parenttype": CATEGORY, "parent": ("in", names)}, limit=1):
			return names
	return None


def get_subcategory_collections(values) -> list[str]:
	"""The categories a `?subcategory=` list covers. Each value is a collection handle or, in an old link,
	an Item Group. Values that name nothing stay as they are, so they match no product."""
	values = list(dict.fromkeys(cstr(value) for value in values if value))
	if not values:
		return []
	categories = frappe.get_all(
		CATEGORY, filters={"enabled": 1, "route_slug": ("in", values)}, fields=["name", "route_slug"]
	)
	handles = {category.route_slug for category in categories}
	names = [category.name for category in categories]
	names += get_mirrored_categories([value for value in values if value not in handles])
	return get_collection_names(names) or values


def get_mirrored_categories(item_groups) -> list[str]:
	"""The enabled categories that mirror these Item Groups or any group below them."""
	from commera.shop_data import get_item_groups_with_descendants

	names = []
	for chunk in create_batch(get_item_groups_with_descendants(list(item_groups)), IN_CLAUSE_CHUNK_SIZE):
		names += frappe.get_all(CATEGORY, filters={"enabled": 1, "item_group": ("in", chunk)}, pluck="name")
	return names


def get_collection_names(categories) -> list[str]:
	"""Every category a collection lists products from: its band, plus the collections mirroring the
	Item Groups that menu entries in the band link."""
	from commera.storefront_cache import get_epoch_cached

	categories = sorted({cstr(name) for name in categories if name})
	if not categories:
		return []
	return get_epoch_cached(
		"collection_names",
		tuple(categories),
		("catalog", "shop"),
		lambda: fetch_collection_names(categories),
		ttl=300,
	)


def fetch_collection_names(categories) -> list[str]:
	from commera.commera_ecommerce.doctype.ecommerce_category.ecommerce_category import (
		ITEM_GROUP_LINK_DOCTYPE,
	)

	names = get_band_names(categories)
	link = DocType(ITEM_GROUP_LINK_DOCTYPE)
	linked_item_groups = []
	for chunk in create_batch(names, IN_CLAUSE_CHUNK_SIZE):
		linked_item_groups += (
			frappe.qb.from_(link)
			.select(link.item_group)
			.distinct()
			.where((link.parenttype == CATEGORY) & link.parent.isin(chunk))
		).run(pluck=True)
	if linked_item_groups:
		names += get_band_names(get_mirrored_categories(linked_item_groups))
	category = DocType(CATEGORY)
	linked_collections = []
	for chunk in create_batch(names, IN_CLAUSE_CHUNK_SIZE):
		linked_collections += (
			frappe.qb.from_(category)
			.select(category.link_collection)
			.where(category.name.isin(chunk) & (category.link_type == "Collection"))
			.where(category.link_collection.isnotnull())
		).run(pluck=True)
	if linked_collections:
		names += get_band_names(linked_collections)
	return list(dict.fromkeys(names))


def get_band_names(categories) -> list[str]:
	"""The enabled categories at or below any of `categories`."""
	top = DocType(CATEGORY).as_("top")
	category = DocType(CATEGORY)
	names = []
	for chunk in create_batch(list(dict.fromkeys(categories)), IN_CLAUSE_CHUNK_SIZE):
		names += (
			frappe.qb.from_(category)
			.join(top)
			.on((category.lft >= top.lft) & (category.rgt <= top.rgt))
			.select(category.name)
			.distinct()
			.where(top.name.isin(chunk) & (top.enabled == 1) & (category.enabled == 1))
			.orderby(category.lft)
		).run(pluck=True)
	return list(dict.fromkeys(names))


def products_in_collections(categories):
	"""Subquery: the products (Style Attribute Configurators) with a row in any of `categories`."""
	row = DocType(COLLECTION_PRODUCT)
	return (
		frappe.qb.from_(row)
		.select(row.product)
		.where((row.parenttype == CATEGORY) & row.parent.isin(list(categories)))
	)


def variant_in_categories(variant, categories):
	"""Criterion: a Style Attribute Variant page whose product sits in any of `categories`."""
	return variant.configurator.isin(products_in_collections(categories))


def product_in_collection(product, categories) -> bool:
	row = DocType(COLLECTION_PRODUCT)
	return bool(
		frappe.qb.from_(row)
		.select(row.name)
		.where((row.parenttype == CATEGORY) & (row.product == product) & row.parent.isin(list(categories)))
		.limit(1)
		.run()
	)


def get_first_collections(products) -> dict[str, dict]:
	"""Each product's first collection with a handle, by tree order: {product: {name, handle, title}}."""
	from commera.shop_data import translate_categories

	row = DocType(COLLECTION_PRODUCT)
	category = DocType(CATEGORY)
	first = {}
	for chunk in create_batch(
		list(dict.fromkeys(product for product in products if product)), IN_CLAUSE_CHUNK_SIZE
	):
		for entry in (
			frappe.qb.from_(row)
			.join(category)
			.on(category.name == row.parent)
			.select(
				row.product, category.name, category.route_slug, category.display_name, category.category_name
			)
			.where((row.parenttype == CATEGORY) & row.product.isin(chunk))
			.where((category.enabled == 1) & category.route_slug.isnotnull() & (category.route_slug != ""))
			.orderby(category.lft)
			.orderby(row.idx)
		).run(as_dict=True):
			first.setdefault(entry.product, entry)
	if not first:
		return {}
	entries = list(first.values())
	labels = translate_categories(
		[{"name": entry.name, "label": entry.display_name or entry.category_name} for entry in entries]
	)
	return {
		entry.product: {"name": entry.name, "handle": entry.route_slug, "title": fields["label"]}
		for entry, fields in zip(entries, labels, strict=True)
	}


def get_product_categories(item_code) -> frozenset[str]:
	"""The categories whose Collection Product rows hold an Item's product (a size counts as its template).
	Memoised per request: a cart asks once per line and per discount."""
	cache = getattr(frappe.local, "commera_product_categories", None)
	if cache is None:
		cache = frappe.local.commera_product_categories = {}
	if item_code in cache:
		return cache[item_code]
	template = frappe.get_cached_value("Item", item_code, "variant_of") or item_code
	configurator = DocType("Style Attribute Configurator")
	row = DocType(COLLECTION_PRODUCT)
	cache[item_code] = frozenset(
		(
			frappe.qb.from_(row)
			.join(configurator)
			.on(configurator.name == row.product)
			.select(row.parent)
			.where((row.parenttype == CATEGORY) & (configurator.item_template == template))
		).run(pluck=True)
	)
	return cache[item_code]


def get_route_slug(slug, name=None) -> str:
	"""`slug`, or `slug_2`, `slug_3`... when another category already uses it."""
	taken = set(
		frappe.get_all(
			CATEGORY,
			filters={"route_slug": ("like", f"{slug}%"), "name": ("!=", name or "")},
			pluck="route_slug",
		)
	)
	candidate, suffix = slug, 1
	while candidate in taken:
		suffix += 1
		candidate = f"{slug}_{suffix}"
	return candidate


def is_collection(category) -> bool:
	"""A category with a storefront handle: a menu tab, a hidden collection, or a menu entry that mirrors an
	Item Group. A plain menu link entry has none until the Store Menu replaces it."""
	return (
		not category.get("parent_ecommerce_category")
		or not category.get("show_in_menu")
		or bool(category.get("item_group"))
	)


def get_product_categories_by_product(products) -> dict[str, list[str]]:
	"""The categories each product has a Collection Product row in."""
	row = DocType(COLLECTION_PRODUCT)
	categories = {}
	for chunk in create_batch(list(products), IN_CLAUSE_CHUNK_SIZE):
		for product, category in (
			frappe.qb.from_(row)
			.select(row.product, row.parent)
			.where((row.parenttype == CATEGORY) & row.product.isin(chunk))
			.orderby(row.idx)
		).run():
			categories.setdefault(product, []).append(category)
	return categories


def get_subcategory_handles(item_groups) -> list[str]:
	"""The `?subcategory=` values for menu links to Item Groups: the handle of the collection mirroring
	each group, or the group's name when none does."""
	handles = get_mirror_handles()
	return [handles.get(item_group, item_group) for item_group in item_groups]


def get_mirror_handles() -> dict[str, str]:
	from commera.storefront_cache import get_epoch_cached

	return get_epoch_cached(
		"mirror_handles",
		(),
		("catalog", "shop"),
		lambda: dict(
			frappe.get_all(
				CATEGORY,
				filters={"enabled": 1, "item_group": ("is", "set"), "route_slug": ("is", "set")},
				fields=["item_group", "route_slug"],
				order_by="lft desc",
				as_list=True,
			)
		),
		ttl=300,
	)
