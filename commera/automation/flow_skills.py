"""The Flow Skills Commera ships for the merchant's AI assistant."""

import frappe

COMMERA_FLOW_SKILLS = (
	"commera/commera",
	"commera/commera-themes",
	"commera/custom-plugins",
	"commera/customers-and-reports",
	"commera/discounts",
	"commera/gift-cards",
	"commera/marketing",
	"commera/markets-languages",
	"commera/orders",
	"commera/products",
	"commera/store-setup",
	"commera/storefront-content",
	"commera/wholesale",
)


def enable_commera_flow_skill(*names: str):
	"""Mark shipped Flow Skills, or all of them, as user-invocable so they appear in Flow's skill picker."""
	if not frappe.db.exists("DocType", "Flow Skill"):
		return
	try:
		from frappe.flow.doctype.flow_skill.flow_skill import sync_skills
	except ImportError:
		return

	names = names or COMMERA_FLOW_SKILLS
	filters = {"name": ("in", names)}
	if frappe.db.count("Flow Skill", filters) < len(names):
		sync_skills()
	frappe.db.set_value("Flow Skill", {**filters, "user_invocable": 0}, "user_invocable", 1)
