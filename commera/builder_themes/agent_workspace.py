"""What Commera gives Bob, Builder's agent, through the builder_agent_workspace hook."""

# Builder imports this module only when it is installed and supports workspaces.
from builder.ai.agent.page.workspace import PageWorkspace

from commera.builder_themes.agent_context import get_agent_context
from commera.builder_themes.agent_tools import get_tools


class CommeraWorkspace(PageWorkspace):
	"""Subclasses PageWorkspace so Commera's plugin home stays valid if Bob opens there."""

	@classmethod
	def get_tools(cls) -> list:
		return get_tools()

	@classmethod
	def get_guide(cls, page_id: str | None) -> str | None:
		return get_agent_context(page_id)
