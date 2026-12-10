import argparse
import csv
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from commera.data.product_taxonomy import get_word_pattern, respell

APP_DIR = Path(__file__).resolve().parents[1] / "commera"
TAXONOMY_FILE = APP_DIR / "data" / "shopify_taxonomy.json"
WORDS_FILE = APP_DIR / "data" / "british_words.json"
OUTPUT_FILE = APP_DIR / "data" / "taxonomy_en_gb.json"
SLICES_DIR = APP_DIR / "public" / "taxonomy"
SLICE_LANGUAGE = "en-gb"
WORD = re.compile(r"[A-Za-z]+")
IZE_WORD = re.compile(r"(iz|yz)(e|es|ed|er|ers|ing|ation|ations)$")
NOT_IZE_WORDS = re.compile(r"siz|priz|seiz|maiz|baiz|^belize$")
MODEL = "haiku"
MODEL_BATCH_SIZE = 60
MODEL_TIMEOUT_SECONDS = 600
MODEL_PROMPT = """You turn American English product taxonomy names into the British English a UK online shop
(John Lewis, Argos, Boots) shows. Each item has the American name, where it is used, and a word-list suggestion.

Rules:
- Change a word only when a UK shopper would expect a different word or spelling. Otherwise return the
  American name unchanged.
- Use -ise spellings (organiser, sanitiser) and British spellings (colour, grey, jewellery, tyre).
- Read the context: "Track Pants" in activewear is "Tracksuit Bottoms", but "Training Pants" under toddler
  underwear stays "Training Pants". A multimeter or a parking meter stays a "meter"; a unit is a "metre".
- Keep brand names, proper nouns, model codes and the casing style of the American name.
- Set "unsure" to true when UK shops are split, or when you are not sure the meaning stays the same.

Reply with a JSON array only, one object per item, in the same order:
[{"key": "...", "british": "...", "unsure": false, "reason": "short reason when changed or unsure"}]

Items:
"""


def main():
	parser = argparse.ArgumentParser(description="Build commera/data/taxonomy_en_gb.json from the taxonomy.")
	parser.add_argument("--review-csv", required=True, type=Path, help="where to write the review CSV")
	parser.add_argument(
		"--previous-taxonomy",
		type=Path,
		help="the shopify_taxonomy.json the current taxonomy_en_gb.json was built from; only new or renamed "
		"entries are processed again",
	)
	arguments = parser.parse_args()

	taxonomy = json.loads(TAXONOMY_FILE.read_text())
	words = json.loads(WORDS_FILE.read_text())
	previous = load_previous(arguments.previous_taxonomy)
	spellings = get_spellings(taxonomy, words["spellings"])
	builder = BritishTaxonomyBuilder(spellings, set(words["context_words"]), previous)

	for entry in get_entries(taxonomy):
		builder.add(entry)
	builder.ask_model()

	british_taxonomy = builder.get_taxonomy(taxonomy["release"])
	OUTPUT_FILE.write_text(
		json.dumps(british_taxonomy, ensure_ascii=False, indent="\t", sort_keys=True) + "\n"
	)
	write_slices(taxonomy, british_taxonomy)
	builder.write_review(arguments.review_csv)
	print(
		f"{OUTPUT_FILE.name}: {len(british_taxonomy['categories'])} categories, "
		f"{len(british_taxonomy['attributes'])} attributes, {len(british_taxonomy['values'])} values"
	)
	print(f"{arguments.review_csv}: {builder.get_review_counts()}")


def load_previous(previous_taxonomy: Path | None) -> dict | None:
	if not previous_taxonomy or not OUTPUT_FILE.exists():
		return None
	return {
		"taxonomy": get_american_names(json.loads(previous_taxonomy.read_text())),
		"british": json.loads(OUTPUT_FILE.read_text()),
	}


def get_american_names(taxonomy: dict) -> dict:
	return {
		"categories": {category_id: name for category_id, name, _parent, _indexes in taxonomy["categories"]},
		"attributes": {handle: name for handle, name, _values in taxonomy["attributes"]},
		"values": {value: value for _handle, _name, values in taxonomy["attributes"] for value in values},
	}


def get_spellings(taxonomy: dict, listed_spellings: dict) -> dict:
	spellings = dict(listed_spellings)
	for text in iterate_texts(taxonomy):
		for word in WORD.findall(text.lower()):
			if word not in spellings and IZE_WORD.search(word) and not NOT_IZE_WORDS.search(word):
				spellings[word] = word.replace("yz", "ys").replace("iz", "is")
	return spellings


def iterate_texts(taxonomy: dict):
	for _category_id, name, _parent, _indexes in taxonomy["categories"]:
		yield name
	for _handle, name, values in taxonomy["attributes"]:
		yield name
		yield from values


def get_entries(taxonomy: dict):
	categories = {}
	for category_id, name, parent_id, _indexes in taxonomy["categories"]:
		parent = categories.get(parent_id)
		path = f"{parent['path']} > {name}" if parent else name
		categories[category_id] = {"kind": "categories", "id": category_id, "american": name, "path": path}
		yield categories[category_id]

	value_context = {}
	for handle, name, values in taxonomy["attributes"]:
		yield {
			"kind": "attributes",
			"id": handle,
			"american": name,
			"path": f"option with values {', '.join(values[:6])}",
		}
		for value in values:
			value_context.setdefault(value, f"value of the option {name}")
	for value, context in value_context.items():
		yield {"kind": "values", "id": value, "american": value, "path": context}


class BritishTaxonomyBuilder:
	def __init__(self, spellings: dict, context_words: set, previous: dict | None):
		self.spellings = spellings
		self.spelling_pattern = get_word_pattern(spellings)
		self.context_words = context_words
		self.previous = previous
		self.names = {"categories": {}, "attributes": {}, "values": {}}
		self.review_rows = []
		self.model_queue = []

	def add(self, entry: dict):
		if self.reuse_previous(entry):
			return
		suggestion = respell(entry["american"], self.spellings, self.spelling_pattern)
		if any(word in self.context_words for word in WORD.findall(entry["american"].lower())):
			self.model_queue.append({**entry, "suggestion": suggestion})
		elif suggestion != entry["american"]:
			self.keep(entry, suggestion, "word list")

	def reuse_previous(self, entry: dict) -> bool:
		if not self.previous:
			return False
		kind, entry_id = entry["kind"], entry["id"]
		if self.previous["taxonomy"][kind].get(entry_id) != entry["american"]:
			return False
		if british := self.previous["british"][kind].get(entry_id):
			self.names[kind][entry_id] = british
		return True

	def keep(self, entry: dict, british: str, source: str, decision: str = ""):
		if british != entry["american"]:
			self.names[entry["kind"]][entry["id"]] = british
		self.review_rows.append(
			{
				"kind": entry["kind"],
				"id": entry["id"],
				"american": entry["american"],
				"british": british,
				"source": source,
				"path": entry["path"],
				"decision": decision,
			}
		)

	def ask_model(self):
		for start in range(0, len(self.model_queue), MODEL_BATCH_SIZE):
			batch = self.model_queue[start : start + MODEL_BATCH_SIZE]
			answers = get_model_answers(batch)
			for index, entry in enumerate(batch):
				answer = answers.get(str(index))
				if not answer or not str(answer.get("british") or "").strip():
					self.keep(entry, entry["suggestion"], "word list", "unsure: the model gave no answer")
					continue
				british = str(answer["british"]).strip()
				decision = f"unsure: {answer.get('reason') or 'model'}" if answer.get("unsure") else ""
				self.keep(entry, british, "model", decision)
			print(f"model: {min(start + MODEL_BATCH_SIZE, len(self.model_queue))}/{len(self.model_queue)}")

	def get_taxonomy(self, release: str) -> dict:
		return {"release": release, "source": "en", "words": self.spellings, **self.names}

	def write_review(self, path: Path):
		with path.open("w", newline="", encoding="utf-8") as review_file:
			writer = csv.DictWriter(
				review_file, fieldnames=["kind", "id", "american", "british", "source", "path", "decision"]
			)
			writer.writeheader()
			writer.writerows(self.review_rows)

	def get_review_counts(self) -> dict:
		counts = {}
		for row in self.review_rows:
			changed = "changed" if row["british"] != row["american"] else "kept"
			key = f"{row['source']} {row['kind']} {changed}"
			counts[key] = counts.get(key, 0) + 1
			if row["decision"].startswith("unsure"):
				counts["unsure"] = counts.get("unsure", 0) + 1
		return dict(sorted(counts.items()))


def get_model_answers(batch: list[dict]) -> dict:
	items = [
		{
			"key": str(index),
			"kind": entry["kind"],
			"american": entry["american"],
			"used in": entry["path"],
			"word list suggestion": entry["suggestion"],
		}
		for index, entry in enumerate(batch)
	]
	prompt = MODEL_PROMPT + json.dumps(items, ensure_ascii=False, indent=1)
	for _attempt in range(2):
		try:
			result = subprocess.run(
				["claude", "-p", "--model", MODEL],
				input=prompt,
				capture_output=True,
				text=True,
				timeout=MODEL_TIMEOUT_SECONDS,
				check=True,
			)
			reply = result.stdout
			answers = json.loads(reply[reply.index("[") : reply.rindex("]") + 1])
			return {str(answer.get("key")): answer for answer in answers if isinstance(answer, dict)}
		except (subprocess.SubprocessError, ValueError) as error:
			print(f"model batch failed: {error}")
	return {}


def write_slices(taxonomy: dict, british_taxonomy: dict):
	names_by_vertical = {}
	for category_id, _name, _parent, _indexes in taxonomy["categories"]:
		names = names_by_vertical.setdefault(category_id.partition("-")[0], {})
		if british := british_taxonomy["categories"].get(category_id):
			names[category_id] = british

	slices_dir = SLICES_DIR / taxonomy["release"] / SLICE_LANGUAGE
	slices_dir.mkdir(parents=True, exist_ok=True)
	for vertical, names in names_by_vertical.items():
		(slices_dir / f"{vertical}.json").write_text(
			json.dumps(
				{"release": taxonomy["release"], "categories": names},
				ensure_ascii=False,
				separators=(",", ":"),
			)
		)


if __name__ == "__main__":
	main()
