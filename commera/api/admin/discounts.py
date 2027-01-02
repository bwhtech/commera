import frappe
from frappe import _
from frappe.query_builder import Case
from frappe.query_builder.functions import Count, Sum
from frappe.utils.data import cint, cstr, flt, getdate, today

from commera.commera.doctype.commera_cart.commera_cart import get_selection_reason
from commera.discounts.activity import get_code_change_note
from commera.discounts.allocations import get_allocations
from commera.discounts.cart_context import get_cart_context
from commera.discounts.codes import (
	add_code,
	enqueue_codes,
	get_code_discount,
	get_discount_code_refusal,
	normalize_code,
)
from commera.discounts.doctype.commera_discount.commera_discount import (
	SHIPPING,
	DiscountCodeError,
	get_company_exchange_rate,
)
from commera.discounts.preview import get_preview_quotation
from commera.discounts.selection import (
	Selection,
	get_unmet_reason,
	is_single_use_spent,
	validate_new_discount_code,
)
from commera.discounts.selection import (
	get_discount as get_live_discount,
)
from commera.platform import telemetry
from commera.platform.list_query import get_readable_criterion, parse_list_conditions

DOCTYPE = "Commera Discount"
PAGE_LENGTH = 20
MAX_PAGE_LENGTH = 100
MAX_TEST_LINES = 20

# The Discounts list's sortable columns and filterable fields; `creation` breaks ties.
DISCOUNT_SORT_FIELDS = {
	"created": "creation",
	"title": "title",
	"used": "times_used",
	"given": "discount_given",
}
DISCOUNT_FILTER_FIELDS = ("method", "discount_type", "times_used", "discount_given")
DISCOUNT_COUNTED_TABS = ("active", "scheduled")

EDITABLE_FIELDS = (
	"title",
	"method",
	"discount_type",
	"enabled",
	"starts_on",
	"ends_on",
	"value_type",
	"value",
	"maximum_discount",
	"fixed_applies_to",
	"currency",
	"tiered",
	"applies_to",
	"exclude_sale_items",
	"buy_requirement",
	"buy_value",
	"uses_per_order",
	"get_quantity",
	"get_value_type",
	"get_value",
	"delivery_options",
	"shipping_percentage",
	"maximum_shipping_rate",
	"minimum_requirement",
	"minimum_subtotal",
	"minimum_quantity",
	"payment_condition",
	"eligibility",
	"combines_with_product",
	"combines_with_order",
	"combines_with_shipping",
	"usage_limit",
	"once_per_customer",
	"budget",
	"campaign",
	"discount_account",
)
TABLES = {
	"tiers": ("minimum_subtotal", "value"),
	"targets": ("role", "target_type", "target"),
	"customer_groups": ("customer_group",),
	"customers": ("customer", "customer_name"),
}
NUMBER_FIELDS = ("minimum_subtotal", "value")
LIST_FIELDS = (
	"name",
	"title",
	"currency",
	"method",
	"discount_type",
	"enabled",
	"starts_on",
	"ends_on",
	"value_type",
	"value",
	"maximum_discount",
	"fixed_applies_to",
	"applies_to",
	"tiered",
	"payment_condition",
	"eligibility",
	"once_per_customer",
	"usage_limit",
	"budget",
	"times_used",
	"discount_given",
	"exclude_sale_items",
	"minimum_requirement",
	"minimum_subtotal",
	"minimum_quantity",
	"buy_requirement",
	"buy_value",
	"get_quantity",
	"get_value_type",
	"get_value",
	"shipping_percentage",
	"combines_with_product",
	"combines_with_order",
	"combines_with_shipping",
)


@frappe.whitelist()
@frappe.read_only()
def get_discounts(
	tab: str = "all",
	search: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	sort_by: str = "created",
	sort_order: str = "desc",
	conditions: list | str | None = None,
):
	frappe.has_permission(DOCTYPE, ptype="read", throw=True)
	if sort_by not in DISCOUNT_SORT_FIELDS:
		frappe.throw(_("Cannot sort by {0}.").format(sort_by))

	discount = frappe.qb.DocType(DOCTYPE)
	narrowing = get_narrowing_condition(discount, search, conditions)
	condition = join_conditions(narrowing, get_tab_condition(discount, tab))

	query = frappe.qb.from_(discount).select(*(discount[field] for field in LIST_FIELDS))
	count = frappe.qb.from_(discount).select(Count(discount.name))
	if condition is not None:
		query, count = query.where(condition), count.where(condition)
	order = frappe.qb.asc if sort_order == "asc" else frappe.qb.desc
	query = query.orderby(discount[DISCOUNT_SORT_FIELDS[sort_by]], order=order)
	if sort_by != "created":
		query = query.orderby(discount.creation, order=order)
	rows = (query.limit(min(cint(page_length) or PAGE_LENGTH, MAX_PAGE_LENGTH)).offset(cint(start))).run(
		as_dict=True
	)

	names = [row.name for row in rows]
	codes = get_code_summaries(names)
	tiers = get_tiers(names)
	matches = get_matched_codes(rows, codes, search)
	return {
		"discounts": [
			{
				**row,
				**codes.get(row.name, {}),
				"tiers": tiers.get(row.name, []),
				"status": get_status(row),
				"matched_code": matches.get(row.name),
			}
			for row in rows
		],
		"total": count.run()[0][0],
		"tab_counts": count_discount_tabs(discount, narrowing),
	}


def get_matched_codes(rows, codes: dict[str, dict], search: str | None) -> dict[str, dict]:
	"""The code a search found a discount by, when nothing else in its row would match: one that was
	replaced, or the exact unique code."""
	text = cstr(search).strip().lower()
	if not text:
		return {}
	unexplained = [
		row.name
		for row in rows
		if text not in f"{row.title} {codes.get(row.name, {}).get('code') or ''}".lower()
	]
	if not unexplained:
		return {}
	code = frappe.qb.DocType("Commera Discount Code")
	found = (
		frappe.qb.from_(code)
		.select(code.discount, code.code, code.is_generated, code.times_used)
		.where(code.discount.isin(unexplained))
		.where(
			((code.retired == 1) & code.code.like(f"%{text}%"))
			| ((code.is_generated == 1) & (code.code == normalize_code(search)))
		)
	).run(as_dict=True)
	return {row.discount: {"code": row.code, "state": get_match_state(row)} for row in found}


def get_match_state(row) -> str:
	if not row.is_generated:
		return "replaced"
	return "used" if row.times_used else "unused"


def get_narrowing_condition(discount, search: str | None, conditions: list | str | None):
	"""What the search box and the Filter control leave, before a tab narrows it further."""
	parsed = parse_list_conditions(conditions, DISCOUNT_FILTER_FIELDS)
	condition = discount.name.isin(
		frappe.qb.get_query(DOCTYPE, fields=["name"], filters=parsed, ignore_permissions=False)
	)
	if search:
		matching = frappe.get_all(
			"Commera Discount Code", filters={"code": ("like", f"%{cstr(search)}%")}, pluck="discount"
		)
		by_text = discount.title.like(f"%{cstr(search)}%")
		condition = join_conditions(
			condition, by_text | discount.name.isin(matching) if matching else by_text
		)
	return condition


def join_conditions(first, second):
	if first is None or second is None:
		return second if first is None else first
	return first & second


def count_discount_tabs(discount, narrowing) -> dict:
	"""The Active and Scheduled tabs' sizes under the same search and filters, in one pass."""
	active, scheduled = (
		Sum(Case().when(get_tab_condition(discount, tab), 1).else_(0)) for tab in DISCOUNT_COUNTED_TABS
	)
	query = frappe.qb.from_(discount).select(active, scheduled)
	if narrowing is not None:
		query = query.where(narrowing)
	counts = query.run()[0]
	return dict(zip(DISCOUNT_COUNTED_TABS, (cint(count) for count in counts), strict=True))


def get_tab_condition(discount, tab: str):
	day = getdate(today())
	if tab in ("active", "used_up"):
		started = discount.starts_on.isnull() | (discount.starts_on <= day)
		running = discount.ends_on.isnull() | (discount.ends_on >= day)
		used_up = ((discount.usage_limit > 0) & (discount.times_used >= discount.usage_limit)) | (
			(discount.budget > 0) & (discount.discount_given >= get_company_budget(discount))
		)
		live = (discount.enabled == 1) & started & running
		return live & used_up if tab == "used_up" else live & used_up.negate()
	if tab == "scheduled":
		return (discount.enabled == 1) & (discount.starts_on > day)
	if tab == "expired":
		# As the status reads: switched off wins over ended, and a start still to come over both dates.
		started = discount.starts_on.isnull() | (discount.starts_on <= day)
		return (discount.enabled == 1) & started & (discount.ends_on < day)
	if tab == "disabled":
		return discount.enabled == 0
	return None


def get_company_budget(discount):
	"""The budget in the company currency, as Discount given is kept, at each discount currency's rate."""
	currencies = frappe.get_all(
		DOCTYPE, filters={"budget": [">", 0], "currency": ["is", "set"]}, pluck="currency", distinct=True
	)
	rates = {currency: get_company_exchange_rate(currency) for currency in currencies}
	foreign = {currency: rate for currency, rate in rates.items() if rate != 1}
	if not foreign:
		return discount.budget
	budget = Case()
	for currency, rate in sorted(foreign.items()):
		budget = budget.when(discount.currency == currency, discount.budget * rate)
	return budget.else_(discount.budget)


def get_status(row) -> str:
	return frappe.get_doc({"doctype": DOCTYPE, **row}).status


def get_tiers(discounts: list[str]) -> dict[str, list[dict]]:
	tiers = {}
	if not discounts:
		return tiers
	for row in frappe.get_all(
		"Commera Discount Tier",
		filters={"parent": ("in", discounts), "parenttype": DOCTYPE},
		fields=["parent", "minimum_subtotal", "value"],
		order_by="idx asc",
	):
		tiers.setdefault(row.parent, []).append(
			{"minimum_subtotal": row.minimum_subtotal, "value": row.value}
		)
	return tiers


def get_code_summaries(discounts: list[str]) -> dict[str, dict]:
	if not discounts:
		return {}
	rows = frappe.get_all(
		"Commera Discount Code",
		filters={"discount": ("in", discounts), "retired": 0},
		fields=["discount", "code", "is_generated", "times_used"],
		order_by="creation asc",
	)
	summaries = {}
	for row in rows:
		summary = summaries.setdefault(
			row.discount, {"code": None, "generated_codes": 0, "generated_codes_used": 0}
		)
		if row.is_generated:
			summary["generated_codes"] += 1
			summary["generated_codes_used"] += 1 if row.times_used else 0
		elif not summary["code"]:
			summary["code"] = row.code
	return summaries


@frappe.whitelist()
@frappe.read_only()
def get_discount(name: str) -> dict:
	frappe.has_permission(DOCTYPE, doc=name, ptype="read", throw=True)
	discount = frappe.get_doc(DOCTYPE, name)
	record = {field: discount.get(field) for field in EDITABLE_FIELDS}
	for table, fields in TABLES.items():
		record[table] = [{field: row.get(field) for field in fields} for row in discount.get(table)]
	add_target_titles(record["targets"])
	return {
		"name": discount.name,
		**record,
		**get_code_summaries([discount.name]).get(
			discount.name, {"code": None, "generated_codes": 0, "generated_codes_used": 0}
		),
		"status": discount.status,
		"discount_class": discount.discount_class,
		"performance": {
			"orders": cint(discount.times_used),
			"discount_given": flt(discount.discount_given),
			"sales": flt(discount.sales),
			"budget_left": discount.budget_left,
		},
	}


def add_target_titles(targets: list[dict]):
	"""Products are picked by name, so a saved one must not read back as its item code."""
	codes = [row["target"] for row in targets if row["target_type"] == "Item"]
	if not codes:
		return
	names = dict(
		frappe.get_all("Item", filters={"name": ["in", codes]}, fields=["name", "item_name"], as_list=True)
	)
	for row in targets:
		if row["target"] in names:
			row["title"] = names[row["target"]]


def note_change(discount: str, text: str):
	"""Codes are records of their own, so the discount's history would not show them otherwise."""
	frappe.get_doc(DOCTYPE, discount).add_comment("Edit", text)


@frappe.whitelist(methods=["POST"])
def save_discount(discount: dict | str) -> dict:
	values = frappe.parse_json(discount)
	name = values.get("name")
	frappe.has_permission(DOCTYPE, ptype="write" if name else "create", throw=True)

	doc = frappe.get_doc(DOCTYPE, name) if name else frappe.new_doc(DOCTYPE)
	doc.update({field: values[field] for field in EDITABLE_FIELDS if field in values})
	for table, fields in TABLES.items():
		# Untouched rows stay, so the history does not say they changed.
		if table in values and has_other_rows(doc.get(table), values[table], fields):
			doc.set(table, [{field: row.get(field) for field in fields} for row in values[table]])
	refuse_part_numbers(doc)
	is_new = doc.is_new()
	if "code" in values and not normalize_code(values["code"]) and not is_new:
		refuse_cleared_code(doc)
	doc.flags.code = values.get("code")
	doc.save()

	if is_new:
		telemetry.capture("discount_created")
	if not is_new and doc.method == "Code" and values.get("code"):
		set_single_code(doc.name, values["code"])
	return get_discount(doc.name)


def refuse_part_numbers(doc):
	"""Frappe would store half a use as 0, which reads as no limit."""
	for df in doc.meta.get("fields", {"fieldtype": "Int", "fieldname": ("in", EDITABLE_FIELDS)}):
		number = flt(doc.get(df.fieldname))
		if number < 0 or number != int(number):
			frappe.throw(_("{0} must be a whole number.").format(_(df.label)))


def refuse_cleared_code(doc):
	"""A blank code changes nothing on the server, so it must not look saved while shoppers still use it."""
	if code := get_code_summaries([doc.name]).get(doc.name, {}).get("code"):
		frappe.throw(_("Enter a code to replace {0}.").format(code))


def has_other_rows(current, rows: list[dict], fields: tuple[str, ...]) -> bool:
	def comparable(row):
		# The form sends numbers as text, so "2000" is the stored 2000.0.
		return [flt(row.get(field)) if field in NUMBER_FIELDS else cstr(row.get(field)) for field in fields]

	return [comparable(row) for row in current] != [comparable(row) for row in rows]


def set_single_code(discount: str, code: str):
	code = normalize_code(code)
	owned = frappe.get_all(
		"Commera Discount Code",
		filters={"discount": discount, "is_generated": 0},
		fields=["name", "times_used", "retired"],
		order_by="creation asc",
	)
	current = [row for row in owned if not row.retired]
	if current and current[0].name == code:
		return
	if any(row.name == code for row in owned):
		frappe.db.set_value("Commera Discount Code", code, "retired", 0)
	else:
		add_code(discount, code)
	for row in current:
		if row.name != code:
			retire_code(row)
	if current:
		note_change(discount, get_code_change_note(current[0].name, code))
		# A new discount is titled with its code, and shoppers read the title in checkout messages.
		if frappe.db.get_value(DOCTYPE, discount, "title") == current[0].name:
			frappe.db.set_value(DOCTYPE, discount, "title", code)


def retire_code(row):
	# A used code is kept so its orders still link, but it no longer works.
	if row.times_used:
		frappe.db.set_value("Commera Discount Code", row.name, "retired", 1)
	else:
		frappe.delete_doc("Commera Discount Code", row.name, ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def delete_discount(name: str):
	frappe.delete_doc(DOCTYPE, name)


@frappe.whitelist(methods=["POST"])
def create_codes(name: str, count: int, prefix: str | None = None) -> dict:
	frappe.has_permission(DOCTYPE, doc=name, ptype="write", throw=True)
	created = enqueue_codes(name, count, prefix or "")
	note_change(name, _("generated {0} unique codes").format(cint(count)))
	return {"created": created, "queued": cint(count) - created}


@frappe.whitelist()
def download_codes(name: str):
	frappe.has_permission(DOCTYPE, doc=name, ptype="read", throw=True)
	rows = frappe.get_all(
		"Commera Discount Code",
		filters={"discount": name, "is_generated": 1},
		fields=["code", "times_used"],
		order_by="creation asc",
	)
	frappe.response["filename"] = f"{name}-codes.csv"
	frappe.response["filecontent"] = "code,used\n" + "".join(
		f"{row.code},{cint(row.times_used)}\n" for row in rows
	)
	frappe.response["type"] = "download"


@frappe.whitelist(methods=["POST"])
@frappe.read_only()
def test_discount(
	discount: dict | str,
	lines: list | str,
	payment_kind: str = "prepaid",
	first_order: int = 0,
	customer: str | None = None,
	delivery: float | None = None,
	codes: list | str | None = None,
) -> dict:
	# With a customer, first_order is ignored: their group and history decide.
	frappe.has_permission(DOCTYPE, ptype="read", throw=True)
	if customer:
		frappe.has_permission("Customer", doc=customer, ptype="read", throw=True)
	values = frappe.parse_json(discount)
	lines = [
		{"item_code": cstr(line["item_code"]), "qty": get_test_quantity(line.get("qty", 1))}
		for line in (frappe.parse_json(lines) or [])[:MAX_TEST_LINES]
		if line.get("item_code")
	]
	if not lines:
		return {"lines": [], "subtotal": 0, "discount": 0, "total": 0, "codes": [], "reasons": []}

	draft = frappe.get_doc({"doctype": DOCTYPE, **{field: values.get(field) for field in EDITABLE_FIELDS}})
	for table, fields in TABLES.items():
		draft.set(table, [{field: row.get(field) for field in fields} for row in values.get(table) or []])
	# The form sends numbers as text, and a never-saved draft is not cast: "0" would read as a limit.
	for doc in (draft, *draft.get_all_children()):
		doc._fix_numeric_types()
	# The test shows the rules' effect today, whatever the switch and dates say.
	title = draft.title or normalize_code(values.get("code")) or _("this discount")
	draft.update({"enabled": 1, "starts_on": None, "ends_on": None, "title": title})
	is_budget_spent = carry_saved_uses(draft, values.get("name"))
	selections = get_test_selections(draft, values, frappe.parse_json(codes) or [])
	flags = {
		"commera_discounts": selections,
		"commera_payment_kind": "cod" if payment_kind == "cod" else "prepaid",
		"commera_first_order": None if customer else bool(cint(first_order)),
	}
	quotation = get_preview_quotation(
		lines, flags=flags, fields={"party_name": customer} if customer else None
	)
	for selection in selections:
		if selection.code and (refusal := get_discount_code_refusal(quotation, selection.code)):
			frappe.throw(refusal, DiscountCodeError)
	code_states, reasons = get_test_outcome(quotation, selections, draft)
	subtotal = sum(flt(item.price_list_rate) * flt(item.qty) for item in quotation.items)
	estimate = preview_payable(quotation, delivery, payment_kind) if delivery is not None else None
	return {
		"estimate": estimate,
		"lines": [
			{
				"item_code": item.item_code,
				"title": item.item_name,
				"qty": flt(item.qty),
				"price": flt(item.price_list_rate),
				"discount": flt(item.custom_code_discount) * flt(item.qty),
				"amount": flt(item.amount),
			}
			for item in quotation.items
		],
		"currency": quotation.currency,
		"subtotal": subtotal,
		"discount": subtotal - flt(quotation.net_total),
		"total": flt(quotation.net_total),
		"codes": code_states,
		"reasons": reasons,
		"budget_limit": None if is_budget_spent else get_reached_budget(quotation, draft),
		"budget_spent": is_budget_spent,
		"includes_discount": any(selection.discount is draft for selection in selections),
	}


def get_test_quantity(value) -> int:
	quantity = flt(value)
	if quantity < 1 or quantity != int(quantity):
		frappe.throw(_("Enter a whole quantity of 1 or more."))
	return int(quantity)


def carry_saved_uses(draft, name: str | None) -> bool:
	"""Tests against what shoppers have used and saved so far. Returns whether the budget is spent: then
	it is tested whole, to show what the rules give."""
	if not name or not frappe.db.exists(DOCTYPE, name):
		return False
	draft.name = name
	draft.discount_given = flt(frappe.db.get_value(DOCTYPE, name, "discount_given"))
	if draft.budget_left != 0:
		return False
	draft.discount_given = 0
	return True


def get_reached_budget(quotation, draft) -> float | None:
	budget_left = draft.get_budget_left(get_cart_context(quotation))
	if budget_left is None:
		return None
	given = sum(flt(row["amount"]) for row in get_allocations(quotation) if row["discount"] == draft.name)
	# A unit rate is rounded down, so a capped discount can end up to a paisa a unit under the budget.
	rounding = 0.01 * sum(flt(item.qty) for item in quotation.items)
	return flt(budget_left, 2) if given and given >= budget_left - rounding else None


def get_test_selections(draft, values: dict, codes: list[str]) -> list[Selection]:
	is_code_discount = draft.method == "Code"
	selections = [] if is_code_discount else [Selection(draft)]
	applied_codes = []
	for code in [normalize_code(code) for code in codes]:
		discount_name = get_code_discount(code)
		is_own_code = code and code == normalize_code(values.get("code"))
		if is_code_discount and (is_own_code or (discount_name and discount_name == values.get("name"))):
			if discount_name and is_single_use_spent(code):
				frappe.throw(_("{0} has already been used.").format(code), DiscountCodeError)
			if applied := next((row for row in selections if row.discount is draft), None):
				frappe.throw(
					_("{0} gives the same discount as {1}, which is already applied.").format(
						code, applied.code
					),
					DiscountCodeError,
				)
			selections.append(Selection(draft, code))
		else:
			validate_new_discount_code(code, applied_codes, active_codes=[])
			discount = get_live_discount(discount_name)
			if discount.discount_class == SHIPPING:
				frappe.throw(
					_(
						"{0} only discounts delivery. Enter the final rate in Delivery after discounts."
					).format(code),
					DiscountCodeError,
				)
			selections.append(Selection(discount, code))
		applied_codes.append(code)
	return selections


def get_test_outcome(quotation, selections: list[Selection], draft) -> tuple[list[dict], list[str]]:
	cart = get_cart_context(quotation)
	chosen = quotation.flags.get("_commera_selected_discounts") or []
	allocations = get_allocations(quotation)
	code_states, reasons = [], []
	for selection in selections:
		if selection.code:
			amount = sum(flt(row["amount"]) for row in allocations if row["code"] == selection.code)
			reason = None if amount else get_selection_reason(cart, selection, chosen)
			code_states.append(
				{
					"code": selection.code,
					"applied": bool(amount),
					"amount": flt(amount, 2),
					"reason": reason,
					"is_own": selection.discount is draft,
				}
			)
		elif reason := get_unmet_reason(selection.discount, cart):
			reasons.append(reason)
		elif len(selections) > 1 and not any(row.discount is selection.discount for row in chosen):
			reasons.append(get_selection_reason(cart, selection, chosen))
	return code_states, [reason[0].upper() + reason[1:] for reason in reasons]


@frappe.whitelist()
@frappe.read_only()
def get_editor_options() -> dict:
	frappe.has_permission(DOCTYPE, ptype="read", throw=True)
	company = frappe.defaults.get_global_default("company")
	return {
		"currency": frappe.get_cached_value("Company", company, "default_currency") if company else None,
		"customer_groups": as_picker_options(
			frappe.get_all("Customer Group", filters={"is_group": 0}, pluck="name", order_by="name")
		),
		"currencies": [
			{"label": currency.name, "value": currency.name, "symbol": currency.symbol}
			for currency in frappe.get_all(
				"Currency", filters={"enabled": 1}, fields=["name", "symbol"], order_by="name"
			)
		],
		"campaigns": frappe.get_all("UTM Campaign", pluck="name", order_by="name"),
		"discount_accounts": frappe.get_all(
			"Account",
			filters={"company": company, "is_group": 0, "disabled": 0},
			pluck="name",
			order_by="name",
			limit=500,
		),
		"delivery_options": as_picker_options(get_delivery_option_titles()),
	}


def as_picker_options(names: list[str]) -> list[dict]:
	return [{"label": name, "value": name} for name in names]


def get_delivery_option_titles() -> list[str]:
	if not frappe.db.exists("DocType", "Shipping Service"):
		return []
	return frappe.get_all("Shipping Service", filters={"enabled": 1}, pluck="title", order_by="title")


@frappe.whitelist()
@frappe.read_only()
def search_targets(target_type: str, search: str | None = None, sellable: int = 0) -> list[dict]:
	# sellable returns variants (each size), not the template products.
	search = f"%{cstr(search)}%"
	if target_type == "Item":
		frappe.has_permission("Item", ptype="read", throw=True)
		rows = frappe.get_list(
			"Item",
			filters={"disabled": 0, "has_variants": 0}
			if cint(sellable)
			else {"disabled": 0, "variant_of": ("is", "not set")},
			or_filters={"name": ("like", search), "item_name": ("like", search)},
			fields=["name", "item_name"],
			order_by="item_name",
			limit=20,
		)
		return [{"label": row.item_name, "value": row.name} for row in rows]
	if target_type == "Item Group":
		frappe.has_permission("Item Group", ptype="read", throw=True)
		item_group = frappe.qb.DocType("Item Group")
		names = (
			frappe.qb.from_(item_group)
			.select(item_group.name)
			.where((item_group.rgt == item_group.lft + 1) & item_group.name.like(search))
			.where(get_readable_criterion("Item Group", item_group.name))
			.orderby(item_group.name)
			.limit(20)
		).run(pluck=True)
		return [{"label": name, "value": name} for name in names]
	if target_type == "Customer":
		frappe.has_permission("Customer", ptype="read", throw=True)
		rows = frappe.get_list(
			"Customer",
			filters={"disabled": 0},
			or_filters={"name": ("like", search), "customer_name": ("like", search)},
			fields=["name", "customer_name", "customer_group"],
			order_by="customer_name",
			limit=20,
		)
		return [
			{"label": row.customer_name, "value": row.name, "description": row.customer_group} for row in rows
		]
	if target_type == "Brand":
		frappe.has_permission("Brand", ptype="read", throw=True)
		names = frappe.get_list(
			"Brand", filters={"name": ("like", search)}, pluck="name", order_by="name", limit=20
		)
		return [{"label": name, "value": name} for name in names]
	frappe.throw(_("Unknown target type {0}.").format(target_type))


def preview_payable(quotation, delivery: float, payment_kind: str) -> dict:
	"""The test rate is the final delivery charge after any shipping discounts."""
	from math import isfinite

	from commera.checkout.charges import (
		add_cod_charge,
		get_charge_amount,
		get_cod_charge,
		set_delivery_charge_row,
	)
	from commera.checkout.cod import get_charge_account_head

	if not isfinite(delivery) or delivery < 0:
		frappe.throw(_("Enter a non-negative delivery charge."))
	set_delivery_charge_row(quotation, delivery, _("Delivery"))
	fee = get_cod_charge(quotation) if payment_kind == "cod" else 0
	if fee:
		add_cod_charge(quotation, fee, get_charge_account_head())
		quotation.calculate_taxes_and_totals()
	payable = get_charge_amount(quotation)
	return {
		"delivery": delivery,
		"cod": fee,
		"tax": flt(
			quotation.grand_total - quotation.net_total - delivery - fee, quotation.precision("grand_total")
		),
		"rounding": flt(payable - quotation.grand_total, quotation.precision("grand_total")),
		"payable": payable,
	}
