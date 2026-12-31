"""A discount's history in the words its form uses, for the Activity timeline."""

import re
from html import escape, unescape

import frappe
from frappe import _
from frappe.locale import get_number_format
from frappe.utils import add_user_info
from frappe.utils.data import flt
from frappe.utils.dateutils import parse_date

from commera.localization.formatter import Formatter
from commera.localization.languages import Language

MAX_VERSIONS = 50
# What an older change is read by: 15 was a percentage or money by the type the discount had then.
CONTEXT_FIELDS = (
	"value_type",
	"get_value_type",
	"buy_requirement",
	"applies_to",
	"currency",
	"discount_type",
)
MINIMUM_FIELDS = ("minimum_requirement", "minimum_subtotal", "minimum_quantity")
# A choice and the number it asks for are one change to the merchant, so the number speaks for both.
NUMBER_OF_CHOICE = {
	"value_type": "value",
	"get_value_type": "get_value",
	"buy_requirement": "buy_value",
}


def get_field_labels() -> dict[str, str]:
	return {
		"title": _("name"),
		"method": _("how shoppers get it"),
		"starts_on": _("start date"),
		"ends_on": _("end date"),
		"value_type": _("value type"),
		"value": _("discount"),
		"maximum_discount": _("maximum discount"),
		"fixed_applies_to": _("what the amount comes off"),
		"currency": _("currency"),
		"tiered": _("spend more, save more"),
		"applies_to": _("what it applies to"),
		"exclude_sale_items": _("skip items already on sale"),
		"buy_requirement": _("what the customer buys"),
		"buy_value": _("quantity or amount to buy"),
		"uses_per_order": _("uses per order"),
		"get_quantity": _("quantity the customer gets"),
		"get_value_type": _("discount on those items"),
		"get_value": _("discount on those items"),
		"delivery_options": _("delivery options"),
		"shipping_percentage": _("discount on delivery"),
		"maximum_shipping_rate": _("highest delivery price"),
		"minimum_requirement": _("minimum purchase"),
		"payment_condition": _("payment method"),
		"eligibility": _("who can use it"),
		"combines_with_product": _("combining with product discounts"),
		"combines_with_order": _("combining with order discounts"),
		"combines_with_shipping": _("combining with shipping discounts"),
		"usage_limit": _("total uses"),
		"once_per_customer": _("once per customer"),
		"budget": _("budget"),
		"campaign": _("campaign"),
		"discount_account": _("discount account"),
	}


def get_option_words() -> dict[str, dict[str, str]]:
	return {
		"method": {"Code": _("Discount code"), "Automatic": _("Automatic")},
		"value_type": {"Percentage": _("Percentage"), "Fixed Amount": _("Fixed amount")},
		"fixed_applies_to": {"Each Item": _("Each product"), "Once Per Order": _("Once per order")},
		"applies_to": {
			"All Products": _("All products"),
			"Specific Products": _("Specific products"),
			"Specific Collections": _("Specific collections"),
			"Specific Brands": _("Specific brands"),
		},
		"buy_requirement": {"Quantity": _("Number of items"), "Amount": _("Amount spent")},
		"get_value_type": {
			"Free": _("Free"),
			"Percentage": _("Percentage off"),
			"Fixed Amount": _("Amount off"),
		},
		"payment_condition": {
			"Any": _("Any payment method"),
			"Prepaid": _("Prepaid only"),
			"Cash On Delivery": _("Cash on delivery only"),
		},
		"eligibility": {
			"Everyone": _("Everyone"),
			"First Order": _("First order only"),
			"Customer Groups": _("Customer groups"),
			"Specific Customers": _("Specific customers"),
		},
	}


def get_table_phrases(context: dict) -> dict[str, str]:
	targets = {
		"Specific Collections": _("changed the collections"),
		"Specific Brands": _("changed the brands"),
	}.get(context["applies_to"], _("changed the products"))
	return {
		"tiers": _("changed the spend tiers"),
		"targets": _("changed the products") if context["discount_type"] == "Buy X Get Y" else targets,
		"customer_groups": _("changed the customer groups"),
		"customers": _("changed the customers"),
	}


def get_discount_activities(discount) -> list[dict]:
	filters = {"ref_doctype": discount.doctype, "docname": discount.name}
	versions = frappe.get_all(
		"Version",
		filters=filters,
		fields=["name", "owner", "creation", "data"],
		order_by="creation desc",
		limit=MAX_VERSIONS,
	)
	notes = frappe.get_all(
		"Comment",
		filters={
			"reference_doctype": discount.doctype,
			"reference_name": discount.name,
			"comment_type": "Edit",
		},
		fields=["name", "owner", "creation", "content"],
	)
	people = {}
	add_user_info({discount.owner, *(row.owner for row in (*versions, *notes))}, people)

	rows = [get_milestone(discount, "created", _("{0} created this discount"), "lucide-plus", people)]
	context_fields = CONTEXT_FIELDS + MINIMUM_FIELDS
	after = {field: discount.get(field) for field in context_fields}
	for version in versions:
		data = frappe.parse_json(version.data or "{}")
		changed = {field: (old, new) for field, old, new in data.get("changed") or []}
		# Newest first, so what held before this change is what held after the next, older one.
		before = {field: changed[field][0] if field in changed else after[field] for field in context_fields}
		rows += get_version_rows(discount, version, data, changed, (before, after), people)
		after = before
	for note in notes:
		rows.append(get_change_row(note, note.name, get_note_change(note.content), people))
	return rows


def get_code_change_note(old: str, new: str) -> str:
	"""What Desk shows of a changed code; get_note_change reads the two codes back from it."""
	return _("changed the code from {0} to {1}").format(f"<b>{escape(old)}</b>", f"<b>{escape(new)}</b>")


def get_note_change(content: str) -> dict:
	codes = [unescape(code) for code in re.findall(r"<b>(.*?)</b>", content)]
	if len(codes) != 2:
		return {"type": "phrase", "text": content}
	return get_diff(_("code"), *codes, "code")


def get_author(user: str, people: dict) -> dict:
	person = people.get(user) or {}
	return {
		"email": person.get("email") or user,
		"fullname": person.get("fullname") or user,
		"image": person.get("image"),
	}


def get_milestone(source, key: str, message: str, icon: str, people: dict) -> dict:
	author = get_author(source.owner, people)
	return {
		"type": "milestone",
		"key": f"discount:{source.name}:{key}",
		"timestamp": str(source.creation),
		"author": author,
		"data": {"label": message.format(author["fullname"]), "icon": icon},
	}


def get_change_row(source, key: str, change: dict, people: dict) -> dict:
	return {
		"type": "version",
		"key": f"discount:{key}",
		"timestamp": str(source.creation),
		"author": get_author(source.owner, people),
		"data": {"name": key, **change},
	}


def get_version_rows(
	discount, version, data: dict, changed: dict, contexts: tuple[dict, dict], people: dict
) -> list[dict]:
	rows = []
	if "enabled" in changed:
		is_on = bool(flt(changed["enabled"][1]))
		message = _("{0} activated this discount") if is_on else _("{0} deactivated this discount")
		icon = "lucide-circle-play" if is_on else "lucide-circle-pause"
		rows.append(get_milestone(version, "enabled", message, icon, people))

	labels = get_field_labels()
	changes = [
		describe_change(discount.meta.get_field(field), labels[field], values, contexts)
		for field, values in changed.items()
		if field in labels and field not in MINIMUM_FIELDS and not is_told_elsewhere(field, changed)
	]
	changes += get_minimum_change(labels["minimum_requirement"], contexts)
	changes += [
		{"type": "phrase", "text": phrase, "fieldname": table}
		for table, phrase in get_table_phrases(contexts[1]).items()
		if has_table_change(data, table) and not (table == "targets" and "applies_to" in changed)
	]
	return rows + [
		get_change_row(version, f"{version.name}-{index}", change, people)
		for index, change in enumerate(changes)
	]


def is_told_elsewhere(field: str, changed: dict) -> bool:
	"""Whether the other half of a choice and its number says it: a set number, or a choice with none."""
	for choice, number in NUMBER_OF_CHOICE.items():
		if choice in changed and number in changed and field in (choice, number):
			has_number = bool(parse_number(changed[number][1]))
			return has_number if field == choice else not has_number
	return False


def get_minimum_change(label: str, contexts: tuple[dict, dict]) -> list[dict]:
	"""The minimum is one rule kept in three fields, so it reads as the one line the form shows."""
	before, after = (get_minimum_words(context) for context in contexts)
	return [] if before == after else [get_diff(label, before, after, "minimum_requirement")]


def get_minimum_words(context: dict) -> str:
	formatter = get_formatter()
	spend, items = (parse_number(context[field]) for field in ("minimum_subtotal", "minimum_quantity"))
	if context["minimum_requirement"] == "Subtotal" and spend:
		return _("Orders from {0}").format(format_number(formatter, spend, "money", context["currency"]))
	if context["minimum_requirement"] == "Quantity" and items:
		if items == 1:
			return _("At least 1 item")
		return _("At least {0} items").format(formatter.number(items))
	return _("No minimum")


def has_table_change(data: dict, table: str) -> bool:
	return any(
		row[0] == table for kind in ("added", "removed", "row_changed") for row in data.get(kind) or []
	)


def describe_change(df, label: str, values: tuple, contexts: tuple[dict, dict]) -> dict:
	if df.fieldtype == "Check":
		text = _("turned on {0}") if flt(values[1]) else _("turned off {0}")
		return {"type": "phrase", "text": text.format(label), "fieldname": df.fieldname}

	before, after = (
		format_value(df, value, context) for value, context in zip(values, contexts, strict=True)
	)
	if not after:
		return {"type": "phrase", "text": _("removed the {0}").format(label), "fieldname": df.fieldname}
	if not before:
		return {
			"type": "diff",
			"prefix": _("set {0} to").format(label),
			"to": after,
			"fieldname": df.fieldname,
		}
	return get_diff(label, before, after, df.fieldname)


def get_diff(label: str, before: str, after: str, fieldname: str) -> dict:
	return {
		"type": "diff",
		"prefix": _("changed {0}").format(label),
		"from": before,
		"to": after,
		"fieldname": fieldname,
	}


def get_formatter() -> Formatter:
	return Formatter(Language.from_code(frappe.local.lang))


def format_value(df, value, context: dict) -> str:
	# A version keeps values as they were shown, and a number that was not set as a bare 0.
	if not value:
		return ""
	text = str(value)
	formatter = get_formatter()
	if df.fieldtype == "Date":
		return formatter.date(parse_date(text))
	if df.fieldtype == "Select":
		return get_option_words().get(df.fieldname, {}).get(text, _(text))
	if df.fieldtype in ("Currency", "Float", "Int"):
		return format_number(formatter, parse_number(text), get_unit(df, context), context["currency"])
	return ", ".join(_(line) for line in text.split("\n") if line)


def get_unit(df, context: dict) -> str | None:
	if df.fieldtype == "Currency":
		return "money"
	return {
		"shipping_percentage": "percent",
		"value": "percent" if context["value_type"] == "Percentage" else "money",
		"get_value": "percent" if context["get_value_type"] == "Percentage" else "money",
		"buy_value": "money" if context["buy_requirement"] == "Amount" else None,
	}.get(df.fieldname)


def format_number(formatter: Formatter, number: float, unit: str | None, currency: str | None) -> str:
	is_whole = number == int(number)
	if unit == "money":
		return formatter.money_text(number, currency, 0 if is_whole else None)
	text = formatter.number(number) if is_whole else f"{number:g}"
	return f"{text}%" if unit == "percent" else text


def parse_number(value) -> float:
	"""A number as stored, or as a version kept it to show, such as "₹ 5,000.50"."""
	if not isinstance(value, str):
		return flt(value)
	number_format = get_number_format()
	digits = re.search(r"-?\d[\d.,' ]*", value)
	number = digits.group() if digits else "0"
	if number_format.thousands_separator:
		number = number.replace(number_format.thousands_separator, "")
	if number_format.decimal_separator:
		number = number.replace(number_format.decimal_separator, ".")
	return flt(number.strip(" ."))
