from dataclasses import dataclass

import frappe
from frappe import _
from frappe.utils.data import cint, cstr, flt

from commera.discounts.cart_context import get_cart_context
from commera.discounts.codes import get_code_discount, get_discount_code_refusal, normalize_code
from commera.discounts.doctype.commera_discount.commera_discount import (
	CommeraDiscount,
	DiscountCodeError,
)
from commera.discounts.holds import FIRST_ORDER, get_first_order_discounts, get_holds
from commera.discounts.usage import has_claimed_first_order, has_used_before, is_first_order

MAX_DISCOUNT_CODES = 5


def clear_automatic_discounts_cache(*_args, **_kwargs):
	from commera.storefront.cache import bump_discounts

	bump_discounts()


def get_automatic_discount_names() -> list[str]:
	from commera.storefront.cache import get_epoch_cached

	return get_epoch_cached(
		"automatic_discounts",
		(),
		("discounts",),
		lambda: frappe.get_all(
			"Commera Discount",
			filters={"enabled": 1, "method": "Automatic"},
			pluck="name",
			order_by="creation",
		),
		ttl=300,
	)


@dataclass
class Selection:
	discount: CommeraDiscount
	code: str | None = None


def get_discount_codes(doc) -> list[str]:
	fieldname = "discount_codes" if doc.doctype == "Commera Cart" else "custom_discount_codes"
	return [code for code in cstr(doc.get(fieldname)).splitlines() if code.strip()]


def get_discount(name: str) -> CommeraDiscount:
	return frappe.get_cached_doc("Commera Discount", name)


def validate_new_discount_code(code: str, codes: list[str], active_codes: list[str] | None = None) -> str:
	# Only active_codes can refuse it for not combining.
	code = normalize_code(code)
	discount_name = get_code_discount(code)
	if not discount_name:
		frappe.throw(_("{0} is not a valid discount code.").format(code), DiscountCodeError)
	if code in codes:
		frappe.throw(_("{0} is already applied.").format(code), DiscountCodeError)
	if len(codes) >= MAX_DISCOUNT_CODES:
		frappe.throw(
			_("A cart holds at most {0} discount codes.").format(MAX_DISCOUNT_CODES), DiscountCodeError
		)

	if is_single_use_spent(code):
		frappe.throw(_("{0} has already been used.").format(code), DiscountCodeError)
	discount = get_discount(discount_name)
	discount.validate_usable()
	for applied_code in codes:
		applied_name = get_code_discount(applied_code)
		if applied_name == discount_name:
			frappe.throw(
				_("{0} gives the same discount as {1}, which is already applied.").format(code, applied_code),
				DiscountCodeError,
			)
		if active_codes is not None and applied_code not in active_codes:
			continue
		if applied_name and not discount.can_combine_with(get_discount(applied_name)):
			frappe.throw(_("{0} cannot be combined with {1}.").format(code, applied_code), DiscountCodeError)
	return code


def get_unusable_code_reason(doc, code: str) -> str | None:
	discount_name = get_code_discount(code)
	if not discount_name:
		return _("{0} is no longer a valid discount code.").format(code)
	if is_single_use_spent(code):
		return _("{0} has already been used.").format(code)
	discount = get_discount(discount_name)
	if reason := discount.get_unusable_reason():
		return reason
	cart = get_cart_context(doc)
	if is_single_use_held(code, cart):
		return _("{0} has already been used.").format(code)
	if is_held_up(discount, cart):
		return _("{0} has been used up.").format(discount.title)
	if discount.once_per_customer and has_used_before(discount.name, cart):
		return _("You have already used {0}.").format(discount.title)
	return get_discount_code_refusal(doc, code)


def is_single_use_spent(code: str) -> bool:
	is_generated, times_used = frappe.get_cached_value(
		"Commera Discount Code", code, ["is_generated", "times_used"]
	)
	return bool(is_generated and times_used)


def is_single_use_held(code: str, cart) -> bool:
	is_generated = frappe.get_cached_value("Commera Discount Code", code, "is_generated")
	return bool(is_generated and get_holds(cart, {"code": code}))


def is_held_up(discount: CommeraDiscount, cart) -> bool:
	"""Whether orders and the payments open in other checkouts take all that is left of the discount."""
	if not discount.name or not (discount.usage_limit or discount.budget_left):
		return False
	holds = get_holds(cart, {"discount": discount.name})
	if not holds:
		return False
	if discount.usage_limit and cint(discount.times_used) + len(holds) >= cint(discount.usage_limit):
		return True
	return discount.get_budget_left(cart) == 0


def get_candidates(doc) -> list[Selection]:
	if doc.flags.commera_discounts is not None:
		return [
			discount if isinstance(discount, Selection) else Selection(discount)
			for discount in doc.flags.commera_discounts
		]

	candidates = []
	cart = get_cart_context(doc)
	for code in get_discount_codes(doc):
		discount_name = get_code_discount(code)
		if (
			discount_name
			and not is_single_use_spent(code)
			and not is_single_use_held(code, cart)
			and not get_discount_code_refusal(doc, code)
		):
			candidates.append(Selection(get_discount(discount_name), code))
	automatic = get_automatic_discount_names()
	return candidates + [Selection(get_discount(name)) for name in automatic]


def get_unmet_reason(discount: CommeraDiscount, cart) -> str | None:
	if reason := discount.get_unmet_condition(cart):
		return reason
	if is_held_up(discount, cart):
		return _("{0} has been used up.").format(discount.title)
	if discount.eligibility == FIRST_ORDER and not can_claim_first_order(cart):
		return _("{0} is for a first order only.").format(discount.title)
	if discount.once_per_customer and has_used_before(discount.name, cart):
		return _("You have already used {0}.").format(discount.title)
	return None


def can_claim_first_order(cart) -> bool:
	is_first = cart.doc.flags.commera_first_order
	if is_first is not None:
		return is_first
	return is_first_order(cart) and not has_claimed_first_order(cart, get_first_order_discounts())
