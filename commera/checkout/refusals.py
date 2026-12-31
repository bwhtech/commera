"""How checkout refuses a cart that is paid, has changed, or cannot be charged."""

import frappe
from frappe import _
from frappe.utils.data import fmt_money


class CheckoutPriceChangedError(frappe.ValidationError):
	pass


def refuse_changed_checkout():
	frappe.throw(
		_("Your checkout has changed. Please review it before placing your order."),
		title=_("Checkout Changed"),
		exc=CheckoutPriceChangedError,
	)


def refuse_changed_total(total: float, currency: str):
	frappe.throw(
		_("Your order total has changed to {0}. Please review it before placing your order.").format(
			fmt_money(total, currency=currency)
		),
		title=_("Order Total Changed"),
		exc=CheckoutPriceChangedError,
	)


def refuse_paid_cart():
	frappe.throw(
		_("This order has already been paid. Open it from your account rather than changing the cart."),
		title=_("Already Paid"),
	)


def refuse_payment(message: str, quotation: str | None = None, **context):
	details = {"quotation": quotation, "user": frappe.session.user, **context}
	frappe.log_error(
		title=f"Checkout refused: {message}"[:140],
		message="\n".join(f"{key}: {value}" for key, value in details.items()),
		reference_doctype="Quotation" if quotation else None,
		reference_name=quotation,
		defer_insert=True,
	)
	frappe.throw(message)
