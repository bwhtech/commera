# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import json
import re
from functools import cache
from pathlib import Path
from typing import NamedTuple

from commera.catalog.swatches import COLOUR_ATTRIBUTE

TAXONOMY_FILE = Path(__file__).with_name("shopify_taxonomy.json")
TAXONOMY_RELEASE = "v2026-11"
SLICE_URL = "/assets/commera/taxonomy/{release}/{vertical}.json"
CATEGORY_PREFIX = "gid://shopify/TaxonomyCategory/"
NON_ALPHANUMERIC = re.compile(r"[^0-9a-z]+")

COLORS = [
	"Black",
	"White",
	"Grey",
	"Navy",
	"Blue",
	"Red",
	"Green",
	"Yellow",
	"Pink",
	"Purple",
	"Brown",
	"Beige",
	"Orange",
	"Gold",
	"Silver",
]

CLOTHING_SIZES = ["XS", "S", "M", "L", "XL", "XXL", "XXXL"]

FABRICS = ["Cotton", "Linen", "Wool", "Silk", "Denim", "Leather", "Polyester", "Viscose"]

FITS = ["Slim", "Regular", "Relaxed", "Oversized"]

SLEEVES = ["Short", "Long", "3/4", "Sleeveless"]

SHADES = ["Fair", "Light", "Medium", "Tan", "Deep"]

BEAUTY_FINISHES = ["Matte", "Dewy", "Satin", "Gloss", "Shimmer"]

SCENTS = ["Floral", "Citrus", "Woody", "Fresh", "Oriental", "Lavender", "Rose", "Vanilla", "Unscented"]

VOLUMES = ["30 ml", "50 ml", "100 ml", "200 ml"]

HOME_MATERIALS = ["Wood", "Metal", "Glass", "Ceramic", "Rattan", "Cotton", "Linen"]

HOME_FINISHES = ["Matte", "Gloss", "Natural"]

BED_SIZES = ["Single", "Double", "Queen", "King"]

WEIGHTS = ["100 g", "250 g", "500 g", "1 kg"]

PACK_SIZES = ["Single", "Pack of 3", "Pack of 6", "Pack of 12"]

FLAVOURS = ["Original", "Spicy", "Sweet", "Salted"]

PHONE_STORAGE = ["64 GB", "128 GB", "256 GB", "512 GB", "1 TB"]

PHONE_MEMORY = ["4 GB", "6 GB", "8 GB", "12 GB"]

CONNECTIVITY = ["Wired", "Wireless", "Bluetooth"]


EVERY_STORE_OPTIONS = {"Color": COLORS, "Size": CLOTHING_SIZES}

CATEGORY_OPTIONS = {
	"Fashion": {"Material": FABRICS, "Fit": FITS, "Sleeve": SLEEVES},
	"Beauty": {"Shade": SHADES, "Finish": BEAUTY_FINISHES, "Scent": SCENTS, "Volume": VOLUMES},
	"Home": {"Material": HOME_MATERIALS, "Finish": HOME_FINISHES, "Bed size": BED_SIZES},
	"Food": {"Weight": WEIGHTS, "Flavour": FLAVOURS, "Pack size": PACK_SIZES},
	"Electronics": {"Storage": PHONE_STORAGE, "Memory": PHONE_MEMORY, "Connectivity": CONNECTIVITY},
}

# ERPNext's setup wizard seeds these long sizes; each is hidden from pickers while no product uses it and
# the short size it duplicates exists.
SUPERSEDED_VALUES = {
	"Size": {
		"Extra Small": "XS",
		"Small": "S",
		"Medium": "M",
		"Large": "L",
		"Extra Large": "XL",
	},
}

STORE_CATEGORY_VERTICALS = {
	"Fashion": ["aa"],
	"Beauty": ["hb"],
	"Home": ["hg", "fr"],
	"Food": ["fb"],
	"Electronics": ["el"],
}
EXCLUDED_CATEGORIES = {"fb-3", "fb-4"}

ATTRIBUTE_NAMES = {
	"color": COLOUR_ATTRIBUTE,
	"fabric": "Material",
	"sleeve-length-type": "Sleeve",
	"makeup-color-shade": "Shade",
	"cosmetic-finish": "Finish",
	"fragrance": "Scent",
	"bedding-size": "Bed size",
	"flavor": "Flavour",
	"connectivity-technology": "Connectivity",
}

SEED_ONLY_ATTRIBUTES = {
	"hb-3": ["Volume"],
	"fb-1": ["Weight", "Pack size"],
	"fb-2": ["Weight", "Pack size"],
	"el-4-8-5": ["Storage", "Memory"],
	"el-6": ["Storage", "Memory"],
}


class TaxonomyCategory(NamedTuple):
	id: str
	name: str
	parent: str
	path: str
	level: int
	attribute_indexes: list[int]
	store_category: str | None
	search_name: str
	search_path: str
	hsn_code: str


class Taxonomy(NamedTuple):
	categories: dict[str, TaxonomyCategory]
	categories_by_path: dict[str, TaxonomyCategory]
	categories_by_name: dict[str, list[TaxonomyCategory]]
	children: dict[str, list[TaxonomyCategory]]
	attributes: list[list]
	american_words: dict[str, str]


@cache
def get_taxonomy() -> Taxonomy:
	with TAXONOMY_FILE.open(encoding="utf-8") as taxonomy_file:
		data = json.load(taxonomy_file)

	store_category_by_vertical = {
		vertical: store_category
		for store_category, verticals in STORE_CATEGORY_VERTICALS.items()
		for vertical in verticals
	}
	categories = {}
	children = {}
	for category_id, name, parent_id, attribute_indexes, hsn_code in data["categories"]:
		parent = categories.get(parent_id)
		path = f"{parent.path} > {name}" if parent else name
		if category_id in EXCLUDED_CATEGORIES:
			store_category = None
		else:
			store_category = parent.store_category if parent else store_category_by_vertical.get(category_id)
		category = TaxonomyCategory(
			id=category_id,
			name=name,
			parent=parent_id,
			path=path,
			level=parent.level + 1 if parent else 0,
			attribute_indexes=attribute_indexes,
			store_category=store_category,
			search_name=get_search_key(name),
			search_path=get_search_key(path),
			hsn_code=hsn_code or (parent.hsn_code if parent else ""),
		)
		categories[category_id] = category
		children.setdefault(parent_id, []).append(category)

	categories_by_name = {}
	for category in sorted(categories.values(), key=lambda category: category.level):
		categories_by_name.setdefault(category.name.casefold(), []).append(category)

	return Taxonomy(
		categories=categories,
		categories_by_path={category.path.casefold(): category for category in categories.values()},
		categories_by_name=categories_by_name,
		children=children,
		attributes=data["attributes"],
		american_words=data["american_words"],
	)


def get_search_key(text: str) -> str:
	return NON_ALPHANUMERIC.sub("", text.casefold())


def find_category(category: str) -> TaxonomyCategory | None:
	taxonomy = get_taxonomy()
	category = category.strip()
	key = category.casefold()
	by_name = taxonomy.categories_by_name.get(key)
	return (
		taxonomy.categories.get(category.removeprefix(CATEGORY_PREFIX))
		or taxonomy.categories_by_path.get(key)
		or (by_name[0] if by_name else None)
	)


def get_category_summary(category: TaxonomyCategory) -> dict:
	return {"id": category.id, "name": category.name, "path": category.path}


def get_seed_values(store_category: str | None, attribute_name: str) -> list[str]:
	return [
		*EVERY_STORE_OPTIONS.get(attribute_name, []),
		*CATEGORY_OPTIONS.get(store_category, {}).get(attribute_name, []),
	]


def get_seed_only_attributes(category: TaxonomyCategory) -> list[str]:
	taxonomy = get_taxonomy()
	attribute_names = []
	while category:
		attribute_names[:0] = SEED_ONLY_ATTRIBUTES.get(category.id, [])
		category = taxonomy.categories.get(category.parent)
	return attribute_names


def get_category_options(category: TaxonomyCategory) -> list[dict]:
	taxonomy = get_taxonomy()
	values_by_name = {}

	def add_values(attribute_name: str, values: list[str]):
		known_values = values_by_name.setdefault(attribute_name, [])
		known_keys = {value.casefold() for value in known_values}
		for value in values:
			if value.casefold() not in known_keys:
				known_values.append(value)
				known_keys.add(value.casefold())

	for index in category.attribute_indexes:
		handle, shopify_name, values = taxonomy.attributes[index]
		attribute_name = ATTRIBUTE_NAMES.get(handle, shopify_name)
		add_values(attribute_name, [*get_seed_values(category.store_category, attribute_name), *values])
	for attribute_name in get_seed_only_attributes(category):
		add_values(attribute_name, get_seed_values(category.store_category, attribute_name))

	seeded_names = [*EVERY_STORE_OPTIONS, *CATEGORY_OPTIONS.get(category.store_category, {})]
	ordered_names = [name for name in seeded_names if name in values_by_name]
	ordered_names += [name for name in values_by_name if name not in ordered_names]
	return [{"name": name, "values": values_by_name[name]} for name in ordered_names]


@cache
def get_option_names() -> tuple[str, ...]:
	names = {}
	seeded_names = [
		*EVERY_STORE_OPTIONS,
		*(name for options in CATEGORY_OPTIONS.values() for name in options),
	]
	shopify_names = (ATTRIBUTE_NAMES.get(handle, name) for handle, name, _values in get_taxonomy().attributes)
	for name in [*seeded_names, *shopify_names]:
		names.setdefault(name.casefold(), name)
	return tuple(sorted(names.values(), key=str.casefold))


def get_store_category_groups(store_category: str) -> list[dict]:
	taxonomy = get_taxonomy()
	return [
		{
			**get_category_summary(group),
			"product_types": [
				get_category_summary(product_type) for product_type in taxonomy.children.get(group.id, [])
			],
		}
		for vertical in STORE_CATEGORY_VERTICALS.get(store_category, [])
		for group in taxonomy.children.get(vertical, [])
		if group.store_category == store_category
	]


def get_vertical(category_id: str) -> str:
	return category_id.partition("-")[0]


def get_category_slice_urls(store_category: str | None) -> list[str]:
	return [
		SLICE_URL.format(release=TAXONOMY_RELEASE, vertical=vertical)
		for vertical in STORE_CATEGORY_VERTICALS.get(store_category, [])
	]


def search_categories(query: str, limit: int, excluded_verticals: frozenset = frozenset()) -> list[dict]:
	american_words = get_taxonomy().american_words
	terms = [get_search_key(term) for term in query.split()]
	terms = [get_search_key(american_words.get(term, term)) for term in terms if term]
	query_key = "".join(terms)
	if not terms:
		return []

	matches = []
	for category in get_taxonomy().categories.values():
		if get_vertical(category.id) in excluded_verticals:
			continue
		if not all(term in category.search_path for term in terms):
			continue
		rank = get_match_rank(category.search_name, query_key)
		matches.append((rank, category.level, len(category.name), category.path, category))

	matches.sort(key=lambda match: match[:4])
	return [get_category_summary(match[-1]) for match in matches[:limit]]


def get_match_rank(search_name: str, query_key: str) -> int:
	if search_name == query_key:
		return 0
	if search_name.startswith(query_key):
		return 1
	if query_key in search_name:
		return 2
	return 3
