#!/usr/bin/env python3
"""Guards for generated e2e plans and specs; the plan format is in .claude/skills/commera-e2e/SKILL.md."""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E2E = ROOT / "e2e"
PLANS = E2E / "plans"
BASE_BRANCH = "develop"

SKIP_REASONS = ("no user-visible behaviour", "ci/docs/test only")
COVERED_BY = re.compile(r"^already covered by `?(?P<spec>[\w./-]+\.spec\.ts)`? > (?P<title>.+)$")
NOT_PRODUCT = re.compile(
	r"^(\.github/|\.claude/|e2e/|docs/|scripts/|commera/tests/)|(^|/)test_[^/]+\.py$|\.md$|"
	r"^(\.pre-commit-config\.yaml|pyproject\.toml|biome\.json|\.gitignore|package(-lock)?\.json)$"
)
MONEY = re.compile(
	r"checkout|payment|refund|(^|[/_.-])cod([/_.-]|$)|discount|stock|fulfil|return|cart|shipping|"
	r"(^|[/_.-])tax(es)?([/_.-]|$)|invoice|pric(e|ing)|(^|/)orders?\.py$|OrderDetail|storefront\.js$",
	re.IGNORECASE,
)
TEST_ID = re.compile(r"^P(?P<pr>\d+)-\d+\b")
SOURCE_REF = re.compile(r"`(?P<path>[\w./\[\]-]+):(?P<line>\d+)`")
FORBIDDEN = re.compile(r"\b(test|describe)\.(skip|fixme|only)\b|\.waitForTimeout\(|(?<![\w.])setTimeout\(")
ISSUE_URL = re.compile(r"https://github\.com/(?P<repo>[\w.-]+/[\w.-]+)/issues/(?P<number>\d+)")
SELECTOR_WINDOW = 15


def main():
	parser = argparse.ArgumentParser()
	commands = parser.add_subparsers(dest="command", required=True)
	window = commands.add_parser("window")
	window.add_argument("--since", default="")
	prs = commands.add_parser("prs")
	prs.add_argument("--since")
	prs.add_argument("--until")
	prs.add_argument("--plan", type=Path)
	for name in ("skeleton", "plan", "write"):
		check = commands.add_parser(name)
		check.add_argument("plan", type=Path)
		check.add_argument("--prs", type=Path, required=True)
		if name == "write":
			check.add_argument("--results", type=Path, required=True)
			check.add_argument("--base", required=True)
	args = parser.parse_args()

	if args.command == "window":
		since, until = get_window(args.since)
		print(f"since={since}\nuntil={until}")
	elif args.command == "prs":
		if args.plan:
			plan = read_plan(args.plan)
			args.since, args.until = plan["since"], plan["until"]
		pulls = get_merged_prs(args.since, args.until)
		json.dump({"since": args.since, "until": args.until, "prs": pulls}, sys.stdout, indent=1)
	elif args.command == "skeleton":
		write_skeleton(args.plan, json.loads(args.prs.read_text()))
	else:
		plan = read_plan(args.plan)
		errors = check_plan(plan, json.loads(args.prs.read_text()))
		if args.command == "write":
			errors += check_specs(args.base)
			errors += check_results(plan, json.loads(args.results.read_text()))
		report(errors)


def report(errors):
	for error in errors:
		print(f"::error::{error}")
	if errors:
		print(f"{len(errors)} problem(s) found", file=sys.stderr)
		sys.exit(1)
	print("e2e plan check passed")


def gh_api(path, *fields):
	command = ["gh", "api", "-X", "GET", path, *[arg for field in fields for arg in ("-f", field)]]
	return json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)


def repository():
	return os.environ.get("GITHUB_REPOSITORY", "bwhtech/commera")


def to_iso(moment):
	return moment.astimezone(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_window(since_input):
	until = to_iso(datetime.datetime.now(datetime.UTC))
	if re.fullmatch(r"\d+", since_input):
		pull = gh_api(f"repos/{repository()}/pulls/{since_input}")
		if not pull.get("merged_at") or pull["base"]["ref"] != BASE_BRANCH:
			sys.exit(f"#{since_input} is not merged into {BASE_BRANCH}")
		return pull["merged_at"], until
	if re.fullmatch(r"\d{4}-\d{2}-\d{2}", since_input):
		return f"{since_input}T00:00:00Z", until
	if since_input:
		sys.exit(f"since must be a date (YYYY-MM-DD) or a PR number, got {since_input!r}")
	previous = sorted(PLANS.glob("*.md"))
	if previous:
		return read_plan(previous[-1])["until"], until
	week_ago = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=7)
	return to_iso(week_ago), until


def get_merged_prs(since, until):
	query = f"repo:{repository()} is:pr is:merged base:{BASE_BRANCH} merged:>={since}"
	pulls, page = [], 1
	while True:
		found = gh_api("search/issues", f"q={query}", "per_page=100", f"page={page}")
		pulls += found["items"]
		if len(pulls) >= found["total_count"] or not found["items"]:
			break
		page += 1
	merged = []
	for pull in pulls:
		merged_at = pull["pull_request"]["merged_at"]
		if not since <= merged_at < until:
			continue
		files = subprocess.run(
			[
				"gh",
				"api",
				"--paginate",
				f"repos/{repository()}/pulls/{pull['number']}/files",
				"--jq",
				".[].filename",
			],
			check=True,
			capture_output=True,
			text=True,
		).stdout.split()
		merged.append(
			{"number": pull["number"], "title": pull["title"], "merged_at": merged_at, "files": files}
		)
	return sorted(merged, key=lambda pull: pull["merged_at"])


def is_money_pr(pull):
	return any(MONEY.search(path) for path in pull["files"] if not NOT_PRODUCT.search(path))


def write_skeleton(path, window):
	rows = "\n".join(
		f"| #{pull['number']} | {pull['title'].replace('|', '/')} | | |" for pull in window["prs"]
	)
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(
		f"# E2E plan: PRs merged {window['since']} to {window['until']}\n\n"
		f"<!-- e2e-window since={window['since']} until={window['until']} -->\n\n"
		"## Coverage\n\n| PR | Title | Status | Tests or reason |\n|---|---|---|---|\n"
		f"{rows}\n\n## Tests\n\n## Needs a decision\n"
	)


def read_plan(path):
	text = path.read_text()
	window = re.search(r"<!-- e2e-window since=(\S+) until=(\S+) -->", text)
	if not window:
		sys.exit(f"{path}: missing the <!-- e2e-window since=… until=… --> line")
	return {
		"path": path,
		"since": window[1],
		"until": window[2],
		"rows": read_coverage(section(text, "Coverage")),
		"tests": read_tests(section(text, "Tests")),
	}


def section(text, heading):
	match = re.search(rf"^## {heading}\s*$(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
	return match[1] if match else ""


def read_coverage(text):
	rows = []
	for line in text.splitlines():
		cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
		if len(cells) < 4 or not re.fullmatch(r"#\d+", cells[0]):
			continue
		rows.append({"number": int(cells[0][1:]), "status": cells[-2], "detail": cells[-1]})
	return rows


def read_tests(text):
	tests = []
	for block in re.split(r"^### ", text, flags=re.MULTILINE)[1:]:
		heading, _, body = block.partition("\n")
		fields = {}
		for match in re.finditer(r"^- (\w+):[ \t]*(.*?)(?=^- \w+:|\Z)", body, re.MULTILINE | re.DOTALL):
			fields[match[1].lower()] = match[2].strip()
		tests.append({"title": heading.strip(), **fields})
	return tests


def check_plan(plan, window):
	errors, merged = [], window["prs"]
	if (plan["since"], plan["until"]) != (window["since"], window["until"]):
		errors.append(
			f"the plan's e2e-window line was changed; it must stay {window['since']} to {window['until']}"
		)
	if plan["path"].stem != plan["until"][:10]:
		errors.append(f"plan file should be named {plan['until'][:10]}.md")
	expected = {pull["number"]: pull for pull in merged}
	rows = {}
	for row in plan["rows"]:
		if row["number"] in rows:
			errors.append(f"#{row['number']} has two rows in Coverage")
		rows[row["number"]] = row
	for number in expected.keys() - rows.keys():
		errors.append(
			f"#{number} ({expected[number]['title']}) was merged in the window but has no Coverage row"
		)
	for number in rows.keys() - expected.keys():
		errors.append(f"#{number} is in Coverage but was not merged into {BASE_BRANCH} in the window")

	tests = {}
	for test in plan["tests"]:
		test_id = TEST_ID.match(test["title"])
		if not test_id:
			errors.append(f"test {test['title']!r} must start with P<pr>-<n>")
			continue
		if test_id[0] in tests:
			errors.append(f"{test_id[0]} is used by two tests")
		tests[test_id[0]] = test
		errors += check_test(test, int(test_id["pr"]), expected)

	for number, row in rows.items():
		pull = expected.get(number)
		if row["status"] == "covered":
			ids = re.findall(r"P\d+-\d+", row["detail"])
			if not ids:
				errors.append(f"#{number} is covered but lists no test ids")
			for test_id in ids:
				if test_id not in tests:
					errors.append(f"#{number} lists {test_id}, which is not under Tests")
				elif not test_id.startswith(f"P{number}-"):
					errors.append(f"#{number} lists {test_id}, which belongs to another PR")
		elif row["status"] == "skipped":
			errors += check_skip(number, row["detail"], pull)
		else:
			errors.append(f"#{number} status must be covered or skipped, got {row['status']!r}")
	for test_id in tests:
		number = int(TEST_ID.match(test_id)["pr"])
		row = rows.get(number)
		if not row or row["status"] != "covered" or test_id not in row["detail"]:
			errors.append(f"{test_id} is under Tests but #{number}'s Coverage row does not list it")
	return errors


def check_skip(number, reason, pull):
	covered_by = COVERED_BY.match(reason)
	if covered_by:
		spec = E2E / covered_by["spec"]
		if not spec.is_file():
			return [f"#{number}: {covered_by['spec']} does not exist"]
		if not quoted_in(covered_by["title"], spec.read_text()):
			return [f"#{number}: {covered_by['spec']} has no test titled {covered_by['title']!r}"]
		return []
	if reason not in SKIP_REASONS:
		return [
			f"#{number}: skip reason must be one of {SKIP_REASONS} or 'already covered by <spec> > <title>'"
		]
	if pull and is_money_pr(pull):
		return [f"#{number} touches a money path, so it can only be skipped as 'already covered by …'"]
	product_files = [path for path in (pull or {}).get("files", []) if not NOT_PRODUCT.search(path)]
	if reason == "ci/docs/test only" and product_files:
		return [f"#{number} is not ci/docs/test only: it changes {', '.join(product_files[:3])}"]
	return []


def quoted_in(title, text):
	return any(f"{quote}{title}{quote}" in text for quote in ("'", '"', "`"))


def check_test(test, number, expected):
	errors, title = [], test["title"]
	for field in ("spec", "pr", "evidence", "selectors", "steps", "expect"):
		if not test.get(field):
			errors.append(f"{title}: missing '- {field.capitalize()}:'")
	if test.get("spec") and not re.fullmatch(r"`(journeys|screens|smoke)/[\w-]+\.spec\.ts`", test["spec"]):
		errors.append(f"{title}: Spec must be `journeys|screens|smoke/<name>.spec.ts`")
	if test.get("pr") and test["pr"] != f"#{number}":
		errors.append(f"{title}: PR is {test['pr']} but the id says #{number}")
	if number not in expected:
		errors.append(f"{title}: #{number} is not in the window")
	evidence = list(SOURCE_REF.finditer(test.get("evidence", "")))
	if not evidence:
		errors.append(f"{title}: Evidence must cite `path:line`")
	for ref in evidence:
		errors += check_ref(title, ref["path"], int(ref["line"]))
	selectors = test.get("selectors", "")
	for line in [] if selectors == "none (API only)" else selectors.splitlines():
		line = line.strip().lstrip("- ")
		if line:
			errors += check_selector(title, line)
	return errors


def check_ref(title, path, line):
	file = ROOT / path
	if not file.is_file():
		return [f"{title}: {path} does not exist"]
	if not 1 <= line <= len(file.read_text().splitlines()):
		return [f"{title}: {path} has no line {line}"]
	return []


def check_selector(title, line):
	refs = list(SOURCE_REF.finditer(line))
	if not refs:
		return [f"{title}: selector {line!r} must cite the `path:line` its label comes from"]
	errors = []
	for ref in refs:
		errors += check_ref(title, ref["path"], int(ref["line"]))
	if errors:
		return errors
	locator = line[: refs[0].start()]
	labels = [
		match[2]
		for match in re.finditer(r"""(['"])(.+?)\1""", locator)
		if not locator[: match.start()].endswith("getByRole(")
	]
	patterns = re.findall(r"/((?:\\/|[^/])+)/([gimsuy]*)", locator)
	nearby = "\n".join(
		"\n".join(lines[max(0, int(ref["line"]) - 1 - SELECTOR_WINDOW) : int(ref["line"]) + SELECTOR_WINDOW])
		for ref in refs
		for lines in [(ROOT / ref["path"]).read_text().splitlines()]
	)
	for label in labels:
		if re.match(r"[.#\[]", label):
			missing = [token for token in re.findall(r"[\w-]{3,}", label) if token not in nearby]
			if missing:
				errors.append(
					f"{title}: {', '.join(missing)} not within {SELECTOR_WINDOW} lines of {refs[0][0]}"
				)
		elif label not in nearby:
			errors.append(f"{title}: {label!r} is not within {SELECTOR_WINDOW} lines of {refs[0][0]}")
	for pattern, flags in patterns:
		if not re.search(pattern, nearby, re.IGNORECASE if "i" in flags else 0):
			errors.append(
				f"{title}: /{pattern}/ matches nothing within {SELECTOR_WINDOW} lines of {refs[0][0]}"
			)
	if not labels and not patterns:
		errors.append(f"{title}: selector {line!r} quotes no label to check")
	return errors


def check_specs(base):
	diff = subprocess.run(
		["git", "diff", "--unified=0", base, "--", "e2e/"],
		check=True,
		capture_output=True,
		text=True,
		cwd=ROOT,
	).stdout
	errors, path = [], ""
	for line in diff.splitlines():
		if line.startswith("+++ "):
			path = line[6:]
		elif line.startswith("+") and FORBIDDEN.search(line):
			errors.append(f"{path}: forbidden in a spec: {line[1:].strip()}")
	return errors


def check_results(plan, results):
	ran = {}

	def walk(suite):
		for spec in suite.get("specs", []):
			for test in spec["tests"]:
				ran.setdefault(spec["title"], []).append({"file": spec["file"], **test})
		for child in suite.get("suites", []):
			walk(child)

	for suite in results.get("suites", []):
		walk(suite)

	errors, planned = [], set()
	for test in plan["tests"]:
		test_id = TEST_ID.match(test["title"])
		if not test_id:
			continue
		planned.add(test_id[0])
		spec = test.get("spec", "").strip("`")
		matches = [
			(title, run)
			for title, runs in ran.items()
			if title.startswith(test["title"])
			for run in runs
			if run["file"].endswith(spec)
		]
		if not matches:
			errors.append(f"{test['title']}: no test with this title ran in {spec}")
			continue
		for title, run in matches:
			errors += check_run(title, run)
	for title in ran:
		test_id = TEST_ID.match(title)
		if test_id and test_id[0] not in planned:
			errors.append(f"{title}: not in the plan")
	return errors


def check_run(title, run):
	if run["status"] != "expected":
		return [f"{title}: {run['status']} in {run['file']}"]
	if run.get("expectedStatus") != "failed":
		return []
	issue = ISSUE_URL.search(title)
	if not issue:
		return [f"{title}: test.fail() needs the filed issue URL in the title"]
	try:
		found = gh_api(f"repos/{issue['repo']}/issues/{issue['number']}")
	except subprocess.CalledProcessError:
		found = {"pull_request": True}
	if "pull_request" in found:
		return [f"{title}: {issue[0]} is not a filed issue"]
	return []


if __name__ == "__main__":
	main()
