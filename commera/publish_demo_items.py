"""Publish all demo items to the website, if products do not show after install_demo_data."""

import frappe

from commera.commera_ecommerce.doctype.bulk_publish_variants.bulk_publish_variants import save_publish_state


def publish_all_demo_items():
	"""Publish all demo product items to website"""

	print("Publishing demo items to website...")

	# Fix Style Attribute Variant routes (remove language prefix)
	savs = frappe.get_all("Style Attribute Variant", fields=["name", "route"])
	sav_fixed = 0

	for sav in savs:
		if sav.route:
			clean_route = sav.route.replace("en/products/", "").replace("ar/products/", "")
			if clean_route != sav.route:
				frappe.db.set_value("Style Attribute Variant", sav.name, "route", clean_route)
				sav_fixed += 1

	# Publish all SAVs that have sizes
	to_publish = [
		sav.name
		for sav in frappe.get_all("Style Attribute Variant", filters={"is_published": 0}, fields=["name"])
		if frappe.db.exists("Color Size Item", {"parent": sav.name})
	]
	# Through the bulk publisher, which also updates the search index and announces product_updated.
	save_publish_state(1, to_publish)
	sav_published = len(to_publish)

	# nosemgrep: frappe-manual-commit  # job only, a crash keeps the items already published
	frappe.db.commit()
	frappe.clear_cache()

	print("\n✅ Complete!")
	print(f"   Fixed SAV routes: {sav_fixed}")
	print(f"   Published SAVs: {sav_published}")
	print("\nVisit: https://your-site.com/en/products")
	print("\nNote: Routes should be clean slugs (e.g., 'tshirt-classic-black')")
	print("      The /en/products/ prefix is added by hooks.py routing")


if __name__ == "__main__":
	publish_all_demo_items()
