# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import json
import re
from collections.abc import Iterable
from functools import cache
from pathlib import Path
from typing import NamedTuple

TAXONOMY_FILE = Path(__file__).with_name("shopify_taxonomy.json")
BRITISH_TAXONOMY_FILE = Path(__file__).with_name("taxonomy_en_gb.json")
TAXONOMY_RELEASE = "v2026-11"
SLICE_URL = "/assets/commera/taxonomy/{release}/{vertical}.json"
BRITISH_SLICE_URL = "/assets/commera/taxonomy/{release}/en-gb/{vertical}.json"
AMERICAN_SPELLING = "en-US"
BRITISH_SPELLING = "en-GB"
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
	british_name: str
	british_path: str
	british_search_name: str
	british_search_path: str


class Taxonomy(NamedTuple):
	categories: dict[str, TaxonomyCategory]
	categories_by_path: dict[str, TaxonomyCategory]
	categories_by_name: dict[str, list[TaxonomyCategory]]
	children: dict[str, list[TaxonomyCategory]]
	attributes: list[list]


@cache
def get_taxonomy() -> Taxonomy:
	with TAXONOMY_FILE.open(encoding="utf-8") as taxonomy_file:
		data = json.load(taxonomy_file)

	store_category_by_vertical = {
		vertical: store_category
		for store_category, verticals in STORE_CATEGORY_VERTICALS.items()
		for vertical in verticals
	}
	british_names = get_british_taxonomy()["categories"]
	categories = {}
	children = {}
	for category_id, name, parent_id, attribute_indexes in data["categories"]:
		parent = categories.get(parent_id)
		path = f"{parent.path} > {name}" if parent else name
		british_name = british_names.get(category_id, name)
		british_path = f"{parent.british_path} > {british_name}" if parent else british_name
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
			british_name=british_name,
			british_path=british_path,
			british_search_name=get_search_key(british_name),
			british_search_path=get_search_key(british_path),
		)
		categories[category_id] = category
		children.setdefault(parent_id, []).append(category)

	categories_by_name = {}
	for category in sorted(categories.values(), key=lambda category: category.level):
		for name in {category.name.casefold(), category.british_name.casefold()}:
			categories_by_name.setdefault(name, []).append(category)

	return Taxonomy(
		categories=categories,
		categories_by_path={
			path.casefold(): category
			for category in categories.values()
			for path in (category.british_path, category.path)
		},
		categories_by_name=categories_by_name,
		children=children,
		attributes=data["attributes"],
	)


def get_search_key(text: str) -> str:
	return NON_ALPHANUMERIC.sub("", text.casefold())


@cache
def get_british_taxonomy() -> dict:
	with BRITISH_TAXONOMY_FILE.open(encoding="utf-8") as british_taxonomy_file:
		return json.load(british_taxonomy_file)


def get_word_pattern(words: Iterable[str]) -> re.Pattern:
	alternatives = "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True))
	return re.compile(rf"(?<![A-Za-z])(?:{alternatives})(?![A-Za-z])", re.IGNORECASE)


def match_case(word: str, replacement: str) -> str:
	if word.isupper() and len(word) > 1:
		return replacement.upper()
	if word[0].isupper():
		return replacement[0].upper() + replacement[1:]
	return replacement


def respell(text: str, words: dict[str, str], pattern: re.Pattern) -> str:
	return pattern.sub(lambda match: match_case(match[0], words[match[0].lower()]), text)


@cache
def get_spelling_words(spelling: str) -> tuple[dict[str, str], re.Pattern]:
	words = get_british_taxonomy()["words"]
	if spelling != BRITISH_SPELLING:
		words = {british: american for american, british in words.items()}
	return words, get_word_pattern(words)


def to_spelling(text: str, spelling: str) -> str:
	return respell(text, *get_spelling_words(spelling))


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


def get_category_summary(category: TaxonomyCategory, spelling: str = AMERICAN_SPELLING) -> dict:
	if spelling == BRITISH_SPELLING:
		return {
			"id": category.id,
			"name": category.british_name,
			"path": category.british_path,
			"spelling": spelling,
		}
	return {"id": category.id, "name": category.name, "path": category.path, "spelling": AMERICAN_SPELLING}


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


def get_category_options(category: TaxonomyCategory, spelling: str = AMERICAN_SPELLING) -> list[dict]:
	taxonomy = get_taxonomy()
	values_by_name = {}

	def add_values(attribute_name: str, values: list[str]):
		known_values = values_by_name.setdefault(to_spelling(attribute_name, AMERICAN_SPELLING), [])
		known_keys = {value.casefold() for value in known_values}
		for value in values:
			value = to_spelling(value, AMERICAN_SPELLING)
			if value.casefold() not in known_keys:
				known_values.append(value)
				known_keys.add(value.casefold())

	for index in category.attribute_indexes:
		handle, shopify_name, values = taxonomy.attributes[index]
		attribute_name = ATTRIBUTE_NAMES.get(handle, shopify_name)
		add_values(attribute_name, [*get_seed_values(category.store_category, attribute_name), *values])
	for attribute_name in get_seed_only_attributes(category):
		add_values(attribute_name, get_seed_values(category.store_category, attribute_name))

	seeded_names = [
		to_spelling(name, AMERICAN_SPELLING)
		for name in [*EVERY_STORE_OPTIONS, *CATEGORY_OPTIONS.get(category.store_category, {})]
	]
	ordered_names = [name for name in seeded_names if name in values_by_name]
	ordered_names += [name for name in values_by_name if name not in ordered_names]
	return [
		{
			"name": get_spelled_option(name, spelling),
			"values": [get_spelled_value(value, spelling) for value in values_by_name[name]],
		}
		for name in ordered_names
	]


@cache
def get_british_attribute_names() -> dict[str, str]:
	british_names = get_british_taxonomy()["attributes"]
	return {
		name: british_names[handle]
		for handle, name, _values in get_taxonomy().attributes
		if handle in british_names
	}


def get_spelled_option(name: str, spelling: str) -> str:
	if spelling != BRITISH_SPELLING:
		return name
	return get_british_attribute_names().get(name) or to_spelling(name, spelling)


def get_spelled_value(value: str, spelling: str) -> str:
	if spelling != BRITISH_SPELLING:
		return value
	return get_british_taxonomy()["values"].get(value) or to_spelling(value, spelling)


def get_store_category_groups(store_category: str, spelling: str = AMERICAN_SPELLING) -> list[dict]:
	taxonomy = get_taxonomy()
	return [
		{
			**get_category_summary(group, spelling),
			"product_types": [
				get_category_summary(product_type, spelling)
				for product_type in taxonomy.children.get(group.id, [])
			],
		}
		for vertical in STORE_CATEGORY_VERTICALS.get(store_category, [])
		for group in taxonomy.children.get(vertical, [])
		if group.store_category == store_category
	]


def get_vertical(category_id: str) -> str:
	return category_id.partition("-")[0]


def get_category_slice_urls(store_category: str | None, url: str = SLICE_URL) -> list[str]:
	return [
		url.format(release=TAXONOMY_RELEASE, vertical=vertical)
		for vertical in STORE_CATEGORY_VERTICALS.get(store_category, [])
	]


def get_search_rank(search_name: str, search_path: str, terms: list[str], query_key: str) -> int | None:
	if not all(term in search_path for term in terms):
		return None
	if search_name == query_key:
		return 0
	if search_name.startswith(query_key):
		return 1
	if query_key in search_name:
		return 2
	return 3


def search_categories(
	query: str,
	limit: int,
	excluded_verticals: frozenset = frozenset(),
	spelling: str = AMERICAN_SPELLING,
) -> list[dict]:
	terms = [get_search_key(term) for term in query.split()]
	terms = [term for term in terms if term]
	if not terms:
		return []
	query_key = "".join(terms)

	matches = []
	for category in get_taxonomy().categories.values():
		if get_vertical(category.id) in excluded_verticals:
			continue
		american_rank = get_search_rank(category.search_name, category.search_path, terms, query_key)
		british_rank = (
			get_search_rank(category.british_search_name, category.british_search_path, terms, query_key)
			if category.british_path != category.path
			else american_rank
		)
		ranks = {AMERICAN_SPELLING: american_rank, BRITISH_SPELLING: british_rank}
		ranks = {each: rank for each, rank in ranks.items() if rank is not None}
		if not ranks:
			continue
		best_rank = min(ranks.values())
		matched_spelling = spelling if ranks.get(spelling) == best_rank else min(ranks, key=ranks.get)
		summary = get_category_summary(category, matched_spelling)
		matches.append((best_rank, category.level, len(summary["name"]), summary["path"], summary))

	matches.sort(key=lambda match: match[:4])
	return [match[-1] for match in matches[:limit]]
