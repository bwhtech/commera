import re
from re import _compiler as sre_compiler
from re import _constants as sre_constants
from re import _parser as sre_parser

import frappe
from frappe import _

# A stored pattern that starts with a language group, such as ^(?P<lang>en|ar)/products$.
# The language patch and the theme matcher must agree on this, so both use it.
LANGUAGE_GROUP_PREFIX = re.compile(r"^\^?\(\?P<lang>[^()]*\)/?")

# page_renderer runs before every built-in renderer: a segment missing here shadows a core path.
RESERVED_PATH_SEGMENTS = frozenset(
	{
		"api",
		"app",
		"assets",
		"backups",
		"commera",
		"desk",
		"files",
		"login",
		"logout",
		"method",
		"og-image",
		"private",
		"robots.txt",
		"sitemap.xml",
		"llms.txt",
		"llms-full.txt",
		"feeds",
		"socket.io",
		"update-password",
		"website_script.js",
	}
)

TEMPLATE_PATH_PATTERN = re.compile(r"^pages/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*(?:\.[A-Za-z0-9_-]+)*\.html$")
GUEST_ALLOWED_ACCOUNT_TEMPLATES = frozenset(
	{
		"pages/account/login.html",
		"pages/account/signup.html",
		"pages/account/orders/detail.html",
		"pages/account/orders/confirmation.html",
	}
)

MAX_ROUTE_PATTERN_LENGTH = 200
MAX_QUANTIFIER_BOUND = 50
MAX_ROUTE_PATH_LENGTH = 1024

REPEAT_OPS = tuple(
	op
	for name in ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT")
	if (op := getattr(sre_constants, name, None)) is not None
)
SLASH_LITERAL = ord("/")


def has_language_group(pattern: str | None) -> bool:
	"""`pattern` starts with a (?P<lang>...) group, as theme routes did under /<lang>/."""
	return drop_language_group(pattern) != (pattern or "")


def drop_language_group(pattern: str | None) -> str:
	return LANGUAGE_GROUP_PREFIX.sub("^", pattern or "", count=1)


def template_requires_auth(template_path: str | None) -> bool:
	path = (template_path or "").strip()
	return path.startswith(("pages/account/", "pages/b2b/")) and path not in GUEST_ALLOWED_ACCOUNT_TEMPLATES


def validate_route_pattern(url_pattern: str | None) -> re.Pattern:
	if not url_pattern or not isinstance(url_pattern, str):
		frappe.throw(_("Route URL pattern is required."))
	if len(url_pattern) > MAX_ROUTE_PATTERN_LENGTH:
		frappe.throw(
			_("Route pattern {0} exceeds the maximum length of {1} characters.").format(
				url_pattern, MAX_ROUTE_PATTERN_LENGTH
			)
		)
	try:
		compiled = re.compile(url_pattern)
		parsed = sre_parser.parse(url_pattern)
	except re.error as error:
		frappe.throw(_("Invalid regex in route {0}: {1}").format(url_pattern, str(error)))

	try:
		check_pattern_complexity(parsed)
	except ValueError as error:
		frappe.throw(_("Route pattern {0} is not allowed: {1}").format(url_pattern, str(error)))

	effective_pattern = drop_language_group(url_pattern)
	if matches_reserved_segment(effective_pattern):
		frappe.throw(_("Route pattern {0} cannot match a reserved path.").format(url_pattern))
	return compiled


def validate_template_path(template_path: str | None, requires_auth: bool | int) -> None:
	path = (template_path or "").strip()
	if not TEMPLATE_PATH_PATTERN.fullmatch(path):
		frappe.throw(_("Invalid theme template path: {0}").format(template_path or ""))
	if template_requires_auth(path) and not requires_auth:
		frappe.throw(_("Template {0} requires authentication.").format(path))


def check_pattern_complexity(subpattern, in_repeat: bool = False) -> None:
	previous_unbounded = False
	for op, av in subpattern:
		if op in (sre_constants.GROUPREF, sre_constants.GROUPREF_EXISTS):
			raise ValueError("backreferences are not supported")
		if op in REPEAT_OPS:
			min_count, max_count, body = av
			is_unbounded = max_count == sre_constants.MAXREPEAT
			if min_count > MAX_QUANTIFIER_BOUND or (not is_unbounded and max_count > MAX_QUANTIFIER_BOUND):
				raise ValueError("quantifier bound is too large")
			repeats = is_unbounded or max_count > 1
			if repeats and in_repeat:
				raise ValueError("nested quantifiers are not supported")
			if repeats and has_branch(body):
				raise ValueError("repeated alternations are not supported")
			if is_unbounded and previous_unbounded:
				raise ValueError("adjacent unbounded quantifiers are not supported")
			check_pattern_complexity(body, in_repeat=in_repeat or repeats)
			previous_unbounded = is_unbounded
			continue
		if op == sre_constants.SUBPATTERN:
			body = av[3]
			check_pattern_complexity(body, in_repeat=in_repeat)
			previous_unbounded = ends_with_unbounded(body)
			continue
		if op == sre_constants.BRANCH:
			for branch in av[1]:
				check_pattern_complexity(branch, in_repeat=in_repeat)
			previous_unbounded = any(ends_with_unbounded(branch) for branch in av[1])
			continue
		if op in (sre_constants.ASSERT, sre_constants.ASSERT_NOT):
			check_pattern_complexity(av[1], in_repeat=in_repeat)
			continue
		previous_unbounded = False


def has_branch(subpattern) -> bool:
	for op, av in subpattern:
		if op == sre_constants.BRANCH:
			return True
		if op in REPEAT_OPS and has_branch(av[2]):
			return True
		if op == sre_constants.SUBPATTERN and has_branch(av[3]):
			return True
		if op in (sre_constants.ASSERT, sre_constants.ASSERT_NOT) and has_branch(av[1]):
			return True
	return False


def ends_with_unbounded(subpattern) -> bool:
	if not subpattern:
		return False
	op, av = subpattern[-1]
	if op in REPEAT_OPS:
		return av[1] == sre_constants.MAXREPEAT
	if op == sre_constants.SUBPATTERN:
		return ends_with_unbounded(av[3])
	if op == sre_constants.BRANCH:
		return any(ends_with_unbounded(branch) for branch in av[1])
	return False


def matches_reserved_segment(effective_pattern: str) -> bool:
	compiled = re.compile(effective_pattern)
	for segment in RESERVED_PATH_SEGMENTS:
		if compiled.match(segment) or compiled.match(f"{segment}/test") or compiled.match(f"/{segment}"):
			return True

	parsed = sre_parser.parse(effective_pattern)
	for prefix_pattern in compile_first_segment_prefixes(parsed):
		for segment in RESERVED_PATH_SEGMENTS:
			if prefix_pattern.match(segment):
				return True
	return False


def compile_first_segment_prefixes(parsed) -> list[re.Pattern]:
	prefixes = []
	for nodes in extract_first_segment_branches(list(parsed)):
		state = sre_parser.State()
		subpattern = sre_parser.SubPattern(
			state,
			[
				(sre_constants.AT, sre_constants.AT_BEGINNING),
				*strip_capturing_groups(nodes, state),
				(sre_constants.AT, sre_constants.AT_END),
			],
		)
		prefixes.append(sre_compiler.compile(subpattern))
	return prefixes


def extract_first_segment_branches(nodes: list) -> list[list]:
	results = [[]]
	for op, av in nodes:
		if op == sre_constants.AT and av in (sre_constants.AT_BEGINNING, sre_constants.AT_BEGINNING_STRING):
			continue
		if op == sre_constants.LITERAL and av == SLASH_LITERAL:
			break
		if op == sre_constants.SUBPATTERN:
			inner_branches = extract_first_segment_branches(list(av[3]))
			hit_slash = contains_slash_literal(av[3])
			results = [prefix + branch for prefix in results for branch in inner_branches]
			if hit_slash:
				break
			continue
		if op == sre_constants.BRANCH:
			branch_options = []
			for branch in av[1]:
				branch_options.extend(extract_first_segment_branches(list(branch)))
			results = [prefix + option for prefix in results for option in branch_options]
			if all(contains_slash_literal(branch) for branch in av[1]):
				break
			continue
		results = [[*prefix, (op, av)] for prefix in results]
	return results


def contains_slash_literal(nodes) -> bool:
	for op, av in nodes:
		if op == sre_constants.LITERAL and av == SLASH_LITERAL:
			return True
		if op == sre_constants.SUBPATTERN and contains_slash_literal(av[3]):
			return True
	return False


def strip_capturing_groups(nodes: list, state) -> list:
	cleaned = []
	for op, av in nodes:
		if op == sre_constants.SUBPATTERN:
			_, add_flags, del_flags, body = av
			inner = sre_parser.SubPattern(state, strip_capturing_groups(list(body), state))
			cleaned.append((op, (None, add_flags, del_flags, inner)))
		elif op in REPEAT_OPS:
			min_count, max_count, body = av
			inner = sre_parser.SubPattern(state, strip_capturing_groups(list(body), state))
			cleaned.append((op, (min_count, max_count, inner)))
		elif op == sre_constants.BRANCH:
			branches = [
				sre_parser.SubPattern(state, strip_capturing_groups(list(branch), state)) for branch in av[1]
			]
			cleaned.append((op, (None, branches)))
		elif op in (sre_constants.ASSERT, sre_constants.ASSERT_NOT):
			direction, body = av
			inner = sre_parser.SubPattern(state, strip_capturing_groups(list(body), state))
			cleaned.append((op, (direction, inner)))
		else:
			cleaned.append((op, av))
	return cleaned
