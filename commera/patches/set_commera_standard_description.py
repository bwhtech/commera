import frappe


def execute():
	# Not left to the record's own sync: that re-import drops the store's captured thumbnail.
	frappe.db.set_value(
		"Shop Theme",
		{"name": "Commera Standard", "description": ("is", "not set")},
		"description",
		"A clean storefront for any catalog",
	)
