import frappe
from frappe.utils import add_to_date

from commera.checkout.guest import retire_guest_cart_key

# A guest checkout makes its own customer in the request that opens it.
OPENING_MINUTES = 10


def execute():
	"""Open guest checkouts booked to a customer older than themselves. The shopper keeps the cart and enters
	the address again. One with a payment open stays as it is, so that payment can finish."""
	checkouts = frappe.get_all(
		"Quotation",
		filters={"custom_guest_cart_key": ("is", "set"), "docstatus": 0, "quotation_to": "Customer"},
		fields=["name", "party_name", "creation"],
	)
	if not checkouts:
		return
	customers = {row.party_name for row in checkouts}
	customer_creation = dict(
		frappe.get_all(
			"Customer", filters={"name": ("in", list(customers))}, fields=["name", "creation"], as_list=True
		)
	)
	being_paid = set(
		frappe.get_all(
			"Gateway Payment Request",
			filters={
				"ref_doctype": "Quotation",
				"ref_docname": ("in", [row.name for row in checkouts]),
				"status": ("in", ["Paid", "Pending"]),
			},
			pluck="ref_docname",
		)
	)
	for row in checkouts:
		created = customer_creation.get(row.party_name)
		if (
			row.name not in being_paid
			and created
			and created < add_to_date(row.creation, minutes=-OPENING_MINUTES)
		):
			retire_guest_cart_key([row.name])
