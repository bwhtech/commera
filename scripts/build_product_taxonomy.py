import argparse
import json
import shutil
import urllib.request
from pathlib import Path

RELEASE_URL = "https://raw.githubusercontent.com/Shopify/product-taxonomy/{tag}/dist/en/{name}.json"
APP_DIR = Path(__file__).resolve().parents[1] / "commera"
OUTPUT_FILE = APP_DIR / "data" / "shopify_taxonomy.json"
SLICES_DIR = APP_DIR / "public" / "taxonomy"
CATEGORY_PREFIX = "gid://shopify/TaxonomyCategory/"
PLACEHOLDER_VALUE = "Other"


def main():
	parser = argparse.ArgumentParser(description="Build commera/data/shopify_taxonomy.json from a release.")
	parser.add_argument("tag", help="Shopify/product-taxonomy release tag, for example v2026-11")
	arguments = parser.parse_args()

	categories = [
		category
		for vertical in download(arguments.tag, "categories")["verticals"]
		for category in vertical["categories"]
	]
	attributes = download(arguments.tag, "attributes")["attributes"]
	taxonomy = build_taxonomy(arguments.tag, categories, attributes)

	OUTPUT_FILE.write_text(json.dumps(taxonomy, ensure_ascii=False, separators=(",", ":")))
	print(
		f"{OUTPUT_FILE.name}: {len(taxonomy['categories'])} categories, "
		f"{len(taxonomy['attributes'])} attributes, {OUTPUT_FILE.stat().st_size} bytes"
	)
	write_slices(taxonomy)


def write_slices(taxonomy: dict):
	rows_by_vertical = {}
	for category_id, name, parent_id, _attribute_indexes in taxonomy["categories"]:
		rows_by_vertical.setdefault(category_id.partition("-")[0], []).append([category_id, name, parent_id])

	shutil.rmtree(SLICES_DIR, ignore_errors=True)
	release_dir = SLICES_DIR / taxonomy["release"]
	release_dir.mkdir(parents=True)
	for vertical, rows in rows_by_vertical.items():
		slice_file = release_dir / f"{vertical}.json"
		slice_file.write_text(
			json.dumps(
				{"release": taxonomy["release"], "categories": rows},
				ensure_ascii=False,
				separators=(",", ":"),
			)
		)
	print(f"{len(rows_by_vertical)} slices in {release_dir.relative_to(APP_DIR.parent)}")


def download(tag: str, name: str) -> dict:
	with urllib.request.urlopen(RELEASE_URL.format(tag=tag, name=name), timeout=300) as response:
		return json.load(response)


def build_taxonomy(tag: str, categories: list[dict], attributes: list[dict]) -> dict:
	attribute_by_handle = {}
	for attribute in attributes:
		values = [value["name"] for value in attribute["values"] if value["name"] != PLACEHOLDER_VALUE]
		attribute_by_handle[attribute["handle"]] = (attribute["name"], values)
		for extended in attribute["extended_attributes"]:
			attribute_by_handle[extended["handle"]] = (extended["name"], values)

	used_handles = sorted(
		{attribute["handle"] for category in categories for attribute in category["attributes"]}
	)
	index_by_handle = {handle: index for index, handle in enumerate(used_handles)}
	path_by_id = {category["id"]: category["full_name"] for category in categories}

	rows = []
	for category in categories:
		parent_id = category["parent_id"] or ""
		expected_path = f"{path_by_id[parent_id]} > {category['name']}" if parent_id else category["name"]
		if category["full_name"] != expected_path:
			raise ValueError(f"{category['id']} path does not follow its parent")
		rows.append(
			[
				category["id"].removeprefix(CATEGORY_PREFIX),
				category["name"],
				parent_id.removeprefix(CATEGORY_PREFIX),
				[index_by_handle[attribute["handle"]] for attribute in category["attributes"]],
			]
		)

	return {
		"release": tag,
		"categories": rows,
		"attributes": [[handle, *attribute_by_handle[handle]] for handle in used_handles],
	}


if __name__ == "__main__":
	main()
