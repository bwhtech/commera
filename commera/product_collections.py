import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.utils import create_batch, cstr, now
from frappe.utils.nestedset import get_root_of
from pypika.terms import ExistsCriterion

from commera.commera_ecommerce.doctype.commera_menu.menu_links import ITEM_GROUP_LINK_DOCTYPE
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
CATEGORY = "Commera Collection"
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


def add_category_collection(item_group) -> str:
	return get_or_add_category_collections([item_group])[item_group]


def get_or_add_category_collections(item_groups) -> dict[str, str]:
	item_groups = list(item_groups)
	if not item_groups:
		return {}
	has_item_group = frappe.db.has_column(CATEGORY, "item_group")
	has_child_links = frappe.db.table_exists(ITEM_GROUP_LINK_DOCTYPE) and frappe.db.exists(
		ITEM_GROUP_LINK_DOCTYPE, {"parenttype": CATEGORY}
	)
	legacy_by_group = get_legacy_collection_links(item_groups, has_item_group, has_child_links)
	return {
		group: legacy_by_group.get(group)
		or add_category_collection_by_title(group, has_item_group, has_child_links)
		for group in item_groups
	}


def get_legacy_collection_links(item_groups, has_item_group, has_child_links):
	if not (has_item_group or has_child_links):
		return {}
	by_group = {}
	child_matches = {}
	collection = DocType(CATEGORY)
	link = DocType(ITEM_GROUP_LINK_DOCTYPE)
	for groups in create_batch(item_groups, IN_CLAUSE_CHUNK_SIZE):
		if has_item_group:
			for row in frappe.get_all(
				CATEGORY,
				filters={"item_group": ("in", groups), "route_slug": ("is", "set"), "enabled": 1},
				fields=["item_group", "name"],
				order_by="creation asc, name asc",
			):
				by_group.setdefault(row.item_group, row.name)
		if has_child_links and (unmapped := [group for group in groups if group not in by_group]):
			other = link.as_("other_link")
			other_links = frappe.qb.from_(other).select(1).where(other.parenttype == CATEGORY)
			other_group = other_links.where(
				(other.parent == link.parent)
				& (other.item_group != link.item_group)
				& (other.item_group != "")
			)
			other_collection = other_links.where(
				(other.item_group == link.item_group) & (other.parent != link.parent)
			)
			query = (
				frappe.qb.from_(link)
				.join(collection)
				.on(link.parent == collection.name)
				.select(link.item_group, collection.name)
				.where(link.parenttype == CATEGORY)
				.where(link.item_group.isin(unmapped))
				.where((collection.route_slug != "") & (collection.enabled == 1))
				.where(~ExistsCriterion(other_group))
				.where(~ExistsCriterion(other_collection))
			)
			if has_item_group:
				query = query.where(collection.item_group.isnull() | (collection.item_group == ""))
			child_matches.update(query.run())
	if (
		child_matches
		and frappe.db.has_column(CATEGORY, "link_type")
		and not frappe.db.has_column(CATEGORY, "show_in_menu")
	):
		from commera.patches.move_category_item_groups_into_collections import (
			get_categories,
			get_collection_item_groups,
		)

		migrated_groups = get_collection_item_groups(get_categories())
		child_matches = {
			group: name for group, name in child_matches.items() if migrated_groups.get(name) == [group]
		}
	return {**by_group, **child_matches}


def add_category_collection_by_title(item_group, has_item_group, has_child_links) -> str:
	filters = {"title": item_group, "route_slug": ("is", "set")}
	# Legacy categories have a required category_name, even when only their descendants linked groups.
	if frappe.db.has_column(CATEGORY, "category_name"):
		filters["category_name"] = ("is", "not set")
	if has_item_group:
		filters["item_group"] = ("is", "not set")
	matches = frappe.get_all(
		CATEGORY,
		filters=filters,
		pluck="name",
		order_by="creation asc, name asc",
		limit=0 if has_child_links else 1,
	)
	for name in matches:
		if not has_child_links or not frappe.db.exists(
			ITEM_GROUP_LINK_DOCTYPE, {"parenttype": CATEGORY, "parent": name}
		):
			return name
	collection = frappe.new_doc(CATEGORY)
	collection.title = item_group
	collection.enabled = 1
	collection.insert(ignore_permissions=True)
	return collection.name


def sync_mirrored_categories(product, item_groups):
	categories = get_or_add_category_collections(group for group in dict.fromkeys(item_groups) if group)
	add_collection_products({name: [product] for name in categories.values()})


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
	if not doc.is_group and is_store_collection(doc.name):
		add_category_collection(doc.name)


def is_store_collection(item_group) -> bool:
	store = frappe.db.get_value("Item Group", STORE_COLLECTIONS, ["lft", "rgt"], as_dict=True)
	group = frappe.db.get_value("Item Group", item_group, ["lft", "rgt"], as_dict=True)
	return bool(store and group and store.lft < group.lft and group.rgt < store.rgt)


def get_product_configurators(item_templates) -> dict[str, str]:
	return dict(
		frappe.get_all(
			"Style Attribute Configurator",
			filters={"item_template": ["in", list(item_templates)]},
			fields=["item_template", "name"],
			as_list=True,
		)
	)


def get_collections_by_product(configurators) -> dict[str, list[str]]:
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
			.orderby(category.creation)
		).run(as_dict=True)
		for entry in rows:
			collections.setdefault(entry.product, []).append(entry.parent)
	return collections


def save_legacy_collections(item_templates):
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
			.on(group.name == category.title)
			.select(row.product, group.name.as_("item_group"))
			.where((row.parenttype == CATEGORY) & row.product.isin(chunk))
			.where(group.rgt == group.lft + 1)
			.orderby(category.creation)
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
	slug = cstr(slug)
	if not slug:
		return None
	for filters in ({"route_slug": slug}, {"name": slug}):
		if name := frappe.db.get_value(CATEGORY, {**filters, "enabled": 1}, "name"):
			return name
	from commera.shop_data import find_menu_root, get_storefront_menu

	root = find_menu_root(get_storefront_menu(), slug)
	return root["collection"] if root and root["link_type"] == "Collection" else None


def get_subcategory_collections(values) -> list[str]:
	values = list(dict.fromkeys(cstr(value) for value in values if value))
	if not values:
		return []
	categories = frappe.get_all(
		CATEGORY, filters={"enabled": 1, "route_slug": ("in", values)}, fields=["name", "route_slug"]
	)
	handles = {category.route_slug for category in categories}
	names = [category.name for category in categories]
	names += get_mirrored_categories([value for value in values if value not in handles])
	return list(dict.fromkeys(names)) or values


def get_mirrored_categories(item_groups) -> list[str]:
	from commera.shop_data import get_item_groups_with_descendants

	names = []
	for chunk in create_batch(get_item_groups_with_descendants(list(item_groups)), IN_CLAUSE_CHUNK_SIZE):
		names += frappe.get_all(CATEGORY, filters={"enabled": 1, "title": ("in", chunk)}, pluck="name")
	return names


def products_in_collections(categories):
	row = DocType(COLLECTION_PRODUCT)
	return (
		frappe.qb.from_(row)
		.select(row.product)
		.where((row.parenttype == CATEGORY) & row.parent.isin(list(categories)))
	)


def variant_in_categories(variant, categories):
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
			.select(row.product, category.name, category.route_slug, category.title)
			.where((row.parenttype == CATEGORY) & row.product.isin(chunk))
			.where((category.enabled == 1) & category.route_slug.isnotnull() & (category.route_slug != ""))
			.orderby(category.creation)
			.orderby(row.idx)
		).run(as_dict=True):
			first.setdefault(entry.product, entry)
	if not first:
		return {}
	entries = list(first.values())
	labels = translate_categories([{"name": entry.name, "label": entry.title} for entry in entries])
	return {
		entry.product: {"name": entry.name, "handle": entry.route_slug, "title": fields["label"]}
		for entry, fields in zip(entries, labels, strict=True)
	}


def get_product_categories(item_code) -> frozenset[str]:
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


def get_product_categories_by_product(products) -> dict[str, list[str]]:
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
				filters={"enabled": 1, "route_slug": ("is", "set")},
				fields=["title", "route_slug"],
				order_by="creation desc",
				as_list=True,
			)
		),
		ttl=300,
	)
