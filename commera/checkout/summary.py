"""What the shopper sees of a cart's charges, taxes, and amount due."""

from frappe.utils.data import flt

from commera.checkout.charges import get_charge_amount, get_charge_lines
from commera.checkout.delivery_settings import get_free_delivery
from commera.discounts.allocations import get_allocations, get_discount_rows, get_price_discount_rows
from commera.gift_cards.allocations import get_amount_due, get_gift_card_allocations, get_gift_card_amount


def get_charge_summary(quotation) -> dict:
	charge_lines = get_charge_lines(quotation.taxes, quotation.shipping_rule, quotation)
	charges = charge_lines["shipping"] + charge_lines["cod_charge"]
	charges += sum(
		line["amount"]
		for line in charge_lines["taxes"] + charge_lines["plugin_fees"]
		if not line.get("included")
	)
	discount_amount = flt(quotation.discount_amount)
	# Derived rather than read: with a Grand Total discount the stored net_total is already partly discounted.
	subtotal = flt(flt(quotation.grand_total) + discount_amount - charges, quotation.precision("grand_total"))
	line_discount = sum(flt(item.get("custom_code_discount")) * flt(item.qty) for item in quotation.items)
	total = get_charge_amount(quotation)
	applied_gift_cards = get_gift_card_allocations(quotation)
	gift_card_total = get_gift_card_amount(quotation)
	amount_due = get_amount_due(quotation)
	return {
		"subtotal": subtotal,
		"items_total": flt(subtotal + line_discount, quotation.precision("grand_total")),
		"discounts": get_price_discount_rows(quotation),
		"shipping_discounts": get_discount_rows(get_allocations(quotation), ("Shipping",)),
		"shipping": charge_lines["shipping"],
		"cod_charge": charge_lines["cod_charge"],
		"plugin_fees": charge_lines["plugin_fees"],
		"taxes": charge_lines["taxes"],
		"tax_summary": charge_lines["tax_summary"],
		"discount_amount": discount_amount,
		"rounding_adjustment": flt(quotation.rounding_adjustment),
		"total": total,
		"applied_gift_cards": applied_gift_cards,
		"gift_card_total": gift_card_total,
		"amount_due": amount_due,
		**get_free_delivery(quotation),
	}
