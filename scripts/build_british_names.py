import argparse
import csv
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from build_product_taxonomy import BRITISH_NAMES_FILE, build_taxonomy, download

WORD = re.compile(r"[A-Za-z]+")
MODEL = "haiku"
WORD_BATCH_SIZE = 400
NAME_BATCH_SIZE = 60
PARALLEL_CALLS = 6
MODEL_TIMEOUT_SECONDS = 900
WORDS_PROMPT = """You convert American English product-catalogue words to British English as a UK shop writes them.
Input: a JSON list of lowercase words from a product taxonomy.
Return a JSON object with ONLY the words a UK shop would write differently:
{"word": {"british": "...", "context": false}}
- Spelling: color -> colour, gray -> grey, jewelry -> jewellery, aluminum -> aluminium, organizer -> organiser,
  center -> centre, catalog -> catalogue, fiber -> fibre, cozy -> cosy, tire -> tyre.
- Retail words: diaper -> nappy, mom -> mum, stroller -> pushchair, faucet -> tap.
- Set "context" to true when the British word depends on what the word means in the name (pants -> trousers
  only for clothing; cart -> trolley only for a shopping cart; check -> cheque only for a bank cheque).
- Never change brand names, proper nouns, place names, units of measure (meter, liter, inch, ounce, gallon),
  sizes, model codes, or words a UK shop spells the same way.
Reply with the JSON object only.

Words:
"""
NAMES_PROMPT = """You turn American English product taxonomy names into the British English a UK shop writes.
Each item has a key, the American name, where it is used, and words that may need a British form.
- Change only those words, and only when the meaning stays exactly the same. Change nothing else.
- Read the context: "Track Pants" in activewear becomes "Tracksuit Bottoms", but "Training Pants" under
  toddler underwear stays "Training Pants".
- Keep brand names, proper nouns, sizes, units of measure, model codes, punctuation and the casing style.
Reply with a JSON object only, mapping each key to the British name: {"0": "...", "1": "..."}

Items:
"""


def main():
	parser = argparse.ArgumentParser(
		description="Build commera/data/british_names.json with the Haiku model."
	)
	parser.add_argument("tag", help="Shopify/product-taxonomy release tag, for example v2026-11")
	parser.add_argument("--review-csv", required=True, type=Path, help="where to write the review CSV")
	arguments = parser.parse_args()

	categories = [
		category
		for vertical in download(arguments.tag, "categories")["verticals"]
		for category in vertical["categories"]
	]
	taxonomy = build_taxonomy(arguments.tag, categories, download(arguments.tag, "attributes")["attributes"])
	entries = list(get_entries(taxonomy))
	words = get_british_words(
		sorted({word.lower() for entry in entries for word in WORD.findall(entry["american"])})
	)
	print(
		f"{len(words)} words have a British form, {sum(word['context'] for word in words.values())} need context"
	)

	spelling_words = {word: answer["british"] for word, answer in words.items() if not answer["context"]}
	context_words = {word for word, answer in words.items() if answer["context"]}
	queued = []
	for entry in entries:
		entry["british"] = respell(entry["american"], spelling_words)
		entry["source"] = "word"
		if context_words & {word.lower() for word in WORD.findall(entry["american"])}:
			queued.append(entry)
	for entry, british in zip(queued, get_british_names(queued, context_words), strict=True):
		if british:
			entry["british"] = british
			entry["source"] = "model"

	changed = [entry for entry in entries if entry["british"] != entry["american"]]
	british_names = {"release": arguments.tag, "categories": {}, "attributes": {}, "values": {}}
	for entry in changed:
		british_names[entry["kind"]][entry["id"]] = entry["british"]
	BRITISH_NAMES_FILE.write_text(
		json.dumps(british_names, ensure_ascii=False, indent="\t", sort_keys=True) + "\n"
	)
	write_review(arguments.review_csv, changed)
	print(
		f"{BRITISH_NAMES_FILE.name}: {len(british_names['categories'])} categories, "
		f"{len(british_names['attributes'])} attributes, {len(british_names['values'])} values"
	)


def get_entries(taxonomy: dict):
	paths = {}
	for category_id, name, parent_id, _indexes in taxonomy["categories"]:
		paths[category_id] = f"{paths[parent_id]} > {name}" if parent_id else name
		yield {"kind": "categories", "id": category_id, "american": name, "path": paths[category_id]}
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


def match_case(word: str, replacement: str) -> str:
	if word.isupper() and len(word) > 1:
		return replacement.upper()
	if word[0].isupper():
		return replacement[0].upper() + replacement[1:]
	return replacement


def respell(text: str, spelling_words: dict) -> str:
	return WORD.sub(lambda match: match_case(match[0], spelling_words.get(match[0].lower(), match[0])), text)


def ask_model(prompt: str) -> dict:
	for _attempt in range(3):
		try:
			reply = subprocess.run(
				["claude", "-p", "--model", MODEL],
				input=prompt,
				capture_output=True,
				text=True,
				timeout=MODEL_TIMEOUT_SECONDS,
				check=True,
			).stdout
			return json.loads(reply[reply.index("{") : reply.rindex("}") + 1])
		except (subprocess.SubprocessError, ValueError) as error:
			print(f"model call failed: {error}")
	return {}


def get_british_words(words: list[str]) -> dict:
	batches = [words[start : start + WORD_BATCH_SIZE] for start in range(0, len(words), WORD_BATCH_SIZE)]
	with ThreadPoolExecutor(PARALLEL_CALLS) as executor:
		answers = executor.map(lambda batch: ask_model(WORDS_PROMPT + json.dumps(batch)), batches)
	british_words = {}
	for batch, answer in zip(batches, answers, strict=True):
		for word in batch:
			found = answer.get(word)
			if isinstance(found, dict) and str(found.get("british") or "").strip().lower() not in ("", word):
				british_words[word] = {
					"british": found["british"].strip(),
					"context": bool(found.get("context")),
				}
	return british_words


def get_british_names(entries: list[dict], context_words: set) -> list[str | None]:
	batches = [entries[start : start + NAME_BATCH_SIZE] for start in range(0, len(entries), NAME_BATCH_SIZE)]

	def ask(batch: list[dict]) -> list[str | None]:
		items = {
			str(index): {
				"name": entry["british"],
				"used in": entry["path"],
				"words": sorted(context_words & {word.lower() for word in WORD.findall(entry["american"])}),
			}
			for index, entry in enumerate(batch)
		}
		answer = ask_model(NAMES_PROMPT + json.dumps(items, ensure_ascii=False, indent=1))
		return [
			str(answer[str(index)]).strip() if answer.get(str(index)) else None for index in range(len(batch))
		]

	with ThreadPoolExecutor(PARALLEL_CALLS) as executor:
		return [name for names in executor.map(ask, batches) for name in names]


def write_review(path: Path, entries: list[dict]):
	with path.open("w", newline="", encoding="utf-8") as review_file:
		writer = csv.DictWriter(
			review_file, fieldnames=["kind", "id", "american", "british", "source", "path"]
		)
		writer.writeheader()
		writer.writerows({field: entry[field] for field in writer.fieldnames} for entry in entries)


if __name__ == "__main__":
	main()
