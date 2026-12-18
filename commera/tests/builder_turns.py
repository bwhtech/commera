"""Bob's turns as Builder makes them, for tests of the tools Commera gives Bob."""


def make_turn(page_id: str | None = None, root: dict | None = None, home: str = "dashboard"):
	"""A turn on the page's own home with `root` as its working tree, or a chat at `home` with no page."""
	from builder.ai.agent.loop import AgentRunner
	from builder.ai.agent.page.workspace import PageWorkspace
	from builder.ai.agent.tree import WorkingTree
	from builder.ai.session import page_home

	target_home = page_home(page_id) if page_id else home
	try:
		from builder.ai.screen import ScreenContext
	except ImportError:
		workspace = PageWorkspace(target_home)
	else:
		workspace = PageWorkspace(ScreenContext(target_home))
	if root is not None:
		workspace.tree = WorkingTree(root)
	turn = AgentRunner("", model="test-model", api_key="test-key", workspace=workspace)
	turn.tool_context.unavailable_tools = turn.tools.unavailable(turn.tool_context)
	return turn


def hold_edits(turn, page_id: str, root: dict) -> None:
	"""Edits to another page that wait for the user's OK, leaving it as `root`."""
	from builder.ai.agent.page_changes import OtherPageEdit
	from builder.ai.agent.tree import WorkingTree

	edit = OtherPageEdit(page_id)
	edit.tree = WorkingTree(root)
	turn.workspace.page_changes.edits[page_id] = edit


def offered(turn) -> set[str]:
	"""The tools the model sees now; a page taken mid-turn changes them."""
	hidden = turn.tools.unavailable(turn.tool_context)
	return {schema["function"]["name"] for schema in turn.tools.schemas(hidden=hidden)}
