import frappe


def execute():
	# Single defaults apply only on first insert, and any later save stored the unset field as 0.
	if not frappe.db.get_single_value("Commera Settings", "guest_order_link_days"):
		frappe.db.set_single_value("Commera Settings", "guest_order_link_days", 21)
