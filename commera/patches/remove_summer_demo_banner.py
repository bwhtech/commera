import frappe


def execute():
	frappe.db.delete(
		"Landing Page Hero Banner",
		{"banner_image": "/assets/commera/images/homepage/demo/hero-3.webp"},
	)
