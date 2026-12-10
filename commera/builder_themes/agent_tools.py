"""The tools Commera gives Bob, Builder's agent, on a theme page, through the builder_agent_tools hook."""

import json

import frappe

from commera.builder_themes.checks import Problem, check_page
from commera.builder_themes.pages import get_page_role
from commera.builder_themes.recipes import RECIPES, get_recipes

CHECK_PAGE = "commera_check_page"
# The Commera plugin's name in Builder: a chat in one of its views lives at a home of this kind.
PLUGIN = "bwhtech/commera"
CHECK_PAGE_DESCRIPTION = (
	"Check a Commera theme page: every binding names a real key of the page's data, and the page has the "
	"parts a store page needs (cart link, add to cart, sizes, product cards, pagination). It lists each "
	"problem with its block and the fix. Call it before you finish a turn that changed a theme page."
)
GET_BLOCK = "commera_get_block"
GET_BLOCK_DESCRIPTION = (
	"Get Commera's store blocks for a theme page, as page markup whose bindings and data-commera-* attributes "
	"are right and whose look fits any theme. With no names you get this page's whole sections (header, "
	"footer and the page's own) and the names of the smaller blocks. Add them with edit_page, or "
	"edit_other_page for another theme page, then restyle them for the theme."
)
NAMES_DESCRIPTION = f"Blocks to get, by name: {', '.join(RECIPES)}."
BLOCK_PAGE_DESCRIPTION = (
	"The page id of another page of this theme, to get its blocks. Leave out for this page."
)
KEEP_BINDINGS = (
	"Restyle freely: layout, styles, tags, text and order are yours. Keep every bind(), repeat(), if() and "
	"data-commera-* attribute as written, or the store parts stop working."
)
PAGE_DESCRIPTION = (
	"The page id of another page of this theme, to check it with the edits you prepared for it. "
	"Leave out to check this page."
)


def get_tools() -> list:
	# Builder is optional, and it calls this hook only when it is installed.
	from builder.ai.agent.registry import Tool

	check_page_tool = Tool(
		name=CHECK_PAGE,
		side="server",
		description=CHECK_PAGE_DESCRIPTION,
		parameters={
			"type": "object",
			"properties": {"page": {"type": "string", "description": PAGE_DESCRIPTION}},
		},
		handler=run_check_page,
		label=("Checking the page for the store", "Checked the page for the store"),
		available=is_theme_page,
	)
	get_block_tool = Tool(
		name=GET_BLOCK,
		side="server",
		description=GET_BLOCK_DESCRIPTION,
		parameters={
			"type": "object",
			"properties": {
				"names": {"type": "array", "items": {"type": "string"}, "description": NAMES_DESCRIPTION},
				"page": {"type": "string", "description": BLOCK_PAGE_DESCRIPTION},
			},
		},
		handler=run_get_block,
		label=("Getting store blocks", "Got store blocks"),
		available=is_theme_page,
	)
	return [check_page_tool, get_block_tool]


def is_theme_page(ctx) -> bool:
	"""The working page is a theme page, or the chat is in Commera's Store themes view and has none yet."""
	page = get_working_page(ctx)
	if page:
		return bool(get_page_role(page))
	home = getattr(getattr(ctx, "workspace", None), "home", None) or ""
	return home.partition(":")[0] == PLUGIN


def get_working_page(ctx) -> str | None:
	"""The page this turn works on. A chat off the editor has none until Bob takes one with work_on_page."""
	return getattr(getattr(ctx, "workspace", None), "page_id", None)


def run_check_page(ctx, args: dict) -> str:
	page, role, why = find_theme_page(ctx, args.get("page"))
	if not role:
		return f"FAILED: {why}"
	return describe(role.page_type, check_page(role.page_type, get_root(ctx, page)))


def run_get_block(ctx, args: dict) -> str:
	_page, role, why = find_theme_page(ctx, args.get("page"))
	if not role:
		return f"FAILED: {why}"
	recipes = {recipe.name: recipe for recipe in get_recipes(role.page_type)}
	names = args.get("names") or []
	if isinstance(names, str):
		names = [names]
	names = list(dict.fromkeys(str(name).strip() for name in names))
	if unknown := [name for name in names if name not in recipes]:
		return (
			f"FAILED: the {role.page_type} page has no block named {', '.join(unknown)}. "
			f"Its blocks: {', '.join(recipes)}."
		)
	chosen = [recipes[name] for name in names] or [recipe for recipe in recipes.values() if recipe.is_section]
	others = [name for name in recipes if not names and not recipes[name].is_section]
	parts = [KEEP_BINDINGS, *(f"{recipe.name}: {recipe.about}\n{recipe.markup}" for recipe in chosen)]
	if others:
		parts.append(f"Smaller blocks of this page, by name: {', '.join(others)}.")
	return "\n\n".join(parts)


def find_theme_page(ctx, reference: str | None) -> tuple[str | None, frappe._dict | None, str]:
	"""The page and its theme role, or why the tool cannot work on it."""
	from builder.ai.agent.tools.query import resolve_page_reference

	reference = (reference or "").strip()
	page, why = resolve_page_reference(reference) if reference else (get_working_page(ctx), "")
	if not page:
		return None, None, f"{why or 'no page to check: pass its page id'}."
	# before the role: a page the user cannot read must not show whether it is a theme page
	if not frappe.has_permission("Builder Page", "read", doc=page):
		return page, None, f"you cannot read page {page}."
	role = get_page_role(page)
	return page, role, "" if role else f"{page} is not a page of a Commera theme."


def get_root(ctx, page: str) -> dict | None:
	"""The page with this turn's edits: Bob checks what it built, not what was saved before."""
	workspace = ctx.workspace
	if page == get_working_page(ctx) and workspace.tree:
		return workspace.tree.root
	# edits to another page wait for the user's OK, so Builder holds them apart from the page
	held = workspace.page_changes.tree_of(page) if hasattr(workspace, "page_changes") else None
	return held.root if held else get_saved_root(page)


def get_saved_root(page: str) -> dict | None:
	draft, published = frappe.db.get_value("Builder Page", page, ["draft_blocks", "blocks"])
	blocks = json.loads(draft or published or "[]")
	return blocks[0] if blocks else None


def describe(page_type: str, problems: list[Problem]) -> str:
	"""The reply Bob reads: FAILED while a problem is open, so it fixes them before it answers the user."""
	if not problems:
		return f"OK: the {page_type} page passes Commera's checks."
	failures = [problem for problem in problems if not problem.is_warning]
	warnings = [problem for problem in problems if problem.is_warning]
	lines = []
	if failures:
		lines.append(f"FAILED: {len(failures)} to fix on the {page_type} page, then check again.")
		lines.extend(describe_problem(problem) for problem in failures)
	else:
		lines.append(f"OK: the {page_type} page has no problems.")
	if warnings:
		lines.append("Warnings (fix them unless the design leaves the part out on purpose):")
		lines.extend(describe_problem(problem) for problem in warnings)
	return "\n".join(lines)


def describe_problem(problem: Problem) -> str:
	if not problem.block:
		return f"- {problem.message}"
	where = f"block {problem.block}"
	if problem.component:
		where += f" of component {problem.component}"
	return f"- {where}: {problem.message}"
