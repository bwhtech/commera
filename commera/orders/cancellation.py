# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils.data import cint

from commera.commera_payment_gateways.payment_entry import is_manual_refund_gateway
from commera.orders.access import is_shoppers_order


def get_cancel_block_reason(
	order_doc,
	*,
	for_update: bool = False,
	check_owner: bool = True,
	has_held_packages: bool | None = None,
) -> str | None:
	"""Return the user-facing reason an order cannot be cancelled, or None if cancellation is allowed."""
	if cint(order_doc.docstatus) > 1:
		return _("Order {0} is already cancelled.").format(order_doc.name)

	if order_doc.status == "To Bill":
		return _(
			"Order {0} has already shipped and can't be cancelled. You can request a return once it is delivered."
		).format(order_doc.name)

	if order_doc.status == "Completed":
		return _(
			"Order {0} has already been delivered and can't be cancelled. You can request a return instead."
		).format(order_doc.name)

	if order_doc.status == "Closed":
		return _("Order cannot be cancelled while it is {0}.").format(_("Closed"))
	if order_doc.status == "On Hold":
		return _("Order cannot be cancelled while it is {0}.").format(_("On hold"))

	if is_manual_refund_gateway(order_doc.get("custom_ecommerce_payment_mode")):
		return _("Contact the store to cancel this order and arrange a manual refund.")

	if has_held_packages:
		return _("This order is already being prepared for shipment.")

	if is_being_prepared(order_doc.name, for_update=for_update):
		return _("This order is already being prepared for shipment.")

	if check_owner and not is_shoppers_order(order_doc):
		return _("Action not allowed")

	return None


def is_being_prepared(order_name: str, *, for_update: bool = False) -> bool:
	# Locking reads under REPEATABLE READ see Delivery Notes committed while the order lock waited.
	live = {"against_sales_order": order_name, "docstatus": ["<", 2]}
	if frappe.db.get_value("Delivery Note Item", live, "name", for_update=for_update):
		return True

	# A carrier booking made straight from the order, with no Delivery Note, would stay live.
	return bool(
		frappe.db.get_value(
			"Shipment",
			{"custom_sales_order": order_name, "docstatus": ["<", 2]},
			"name",
			for_update=for_update,
		)
	)


def can_cancel_order(
	order_doc,
	*,
	check_owner: bool = True,
	has_held_packages: bool | None = None,
) -> bool:
	"""Single cancel-eligibility check shared by the storefront view and server cancel endpoint."""
	return (
		get_cancel_block_reason(
			order_doc,
			for_update=False,
			check_owner=check_owner,
			has_held_packages=has_held_packages,
		)
		is None
	)


def validate_shoppers_order(order_id: str) -> None:
	"""Raise DoesNotExistError unless the session's shopper placed this order, with no locking read."""
	order = frappe.db.get_value("Sales Order", order_id, ["name", "owner"], as_dict=True)
	if not order or not is_shoppers_order(order):
		frappe.throw(_("Order {0} not found").format(order_id), frappe.DoesNotExistError)


def validate_can_cancel(order_doc, *, check_owner: bool = True) -> None:
	"""Raise PermissionError or ValidationError if the order cannot be cancelled, using locking reads."""
	if check_owner and not is_shoppers_order(order_doc):
		frappe.throw(
			_("You do not have permission to cancel order {0}.").format(order_doc.name),
			frappe.PermissionError,
		)
	reason = get_cancel_block_reason(order_doc, for_update=True, check_owner=False)
	if reason:
		frappe.throw(reason)
