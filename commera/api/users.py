import frappe

from commera.checkout.addresses import delete_shopper_address


@frappe.whitelist(methods=["POST"])
def delete_user_address(address_id: str):
	"""Delete a user address by its ID."""
	delete_shopper_address(address_id)
