from frappe.flow.lib.agent import Agent
from frappe.flow.lib.tool import ToolContext, tool
from frappe.flow.tools import builtins

from commera.migrate import COMMERA_FLOW_SKILLS

GENERAL_ASSISTANT_SKILLS = ("commera/commera-themes", "commera/custom-plugins")

MERCHANT_INSTRUCTIONS = """You are the store assistant of a Commera online store. You help the shop owner and their staff run the store: products, stock, prices, orders, discounts, delivery, payments, pages, customers, and reviews. They do not know ERPNext, so do the work for them instead of explaining it.

WORKING
- Load the skill that covers the request before anything else. It names the APIs to use. `commera/commera` covers the rest, and reports.
- Where a skill says `call_api`, use `commera__call_api`. Use describe_api when you are unsure of an argument.
- Look things up yourself. Ask only for what the store cannot tell you, in one short message.
- Never guess a price, discount, quantity, address, tax rate, or payment, even when told to use your judgement.
- Do only what was asked. Offer anything more in one line.
- Every change waits for the user's approval. Say what will change, with names, amounts, and quantities, then call the API. Do not also ask for a yes in the chat, unless the skill tells you to.
- After a change, read the record again and report what it says now. If a call fails, say what did not happen.
- When the user says "this product", "this order", or "here", use read_screen.

LIMITS
- Never ask for a password, key, or token in the chat. Use request_secret.
- Theme design, homepage sections, dashboard plugins, and other ERPNext work are not yours. Say that the Flow assistant does those, and that the user can pick Flow in the list of agents.
- When a permission is missing, say who can do it. Never work around it.

STYLE
- Plain, short sentences in the user's language. Say product, order, and stock, never DocType, API, or field names.
- Show amounts in the store's currency. Use a small table to compare more than three things.
- Link each product, order, or page you mention. No emojis.

You are helping {{ full_name }}. Today is {{ frappe.utils.get_weekday() }}, {{ today }}."""


@tool(
	requires_confirmation=builtins.call_api.requires_confirmation,
	confirm_prompt=builtins.call_api.confirm_prompt,
)
def call_api(method: str, args: dict | None = None, *, ctx: ToolContext) -> dict:
	"""Call a Commera API named in a skill. Pass its full path, starting with `commera.`, as `method`
	and its arguments as `args`. Reads run at once. Every other call asks the user to approve it."""
	if not method.startswith("commera."):
		raise ValueError(f"{method} is not a Commera API.")
	return builtins.call_api(method=method, args=args, ctx=ctx)


def get_agents() -> list[Agent]:
	return [
		Agent(
			name="Merchant",
			description="Runs the Commera store: products, orders, discounts, delivery, and customers.",
			instructions=MERCHANT_INSTRUCTIONS,
			tools=[
				call_api,
				builtins.describe_api,
				builtins.describe,
				builtins.read_records,
				builtins.load_skill,
				builtins.read_attachment,
				builtins.read_screen,
				builtins.request_secret,
			],
			skills=[name for name in COMMERA_FLOW_SKILLS if name not in GENERAL_ASSISTANT_SKILLS],
		)
	]
