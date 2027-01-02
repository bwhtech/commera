"""Publish every unpublished product that has sizes, if products do not show after the demo install."""

import frappe

from commera.catalog.publish import get_writable_variants, save_publish_state


def publish_all_demo_items():
	"""Publish all demo product items to website"""
	frappe.has_permission("Style Attribute Variant", "write", throw=True)

	print("Publishing demo items to website...")

	# Fix Style Attribute Variant routes (remove language prefix)
	savs = frappe.get_all("Style Attribute Variant", fields=["name", "route"])
	writable = set(get_writable_variants([sav.name for sav in savs]))
	sav_fixed = 0

	for sav in savs:
		if sav.name not in writable:
			continue
		if sav.route:
			clean_route = sav.route.replace("en/products/", "").replace("ar/products/", "")
			if clean_route != sav.route:
				frappe.db.set_value("Style Attribute Variant", sav.name, "route", clean_route)
				sav_fixed += 1

	# Publish all SAVs that have sizes
	to_publish = [
		sav.name
		for sav in frappe.get_all("Style Attribute Variant", filters={"is_published": 0}, fields=["name"])
		if sav.name in writable and frappe.db.exists("Color Size Item", {"parent": sav.name})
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
