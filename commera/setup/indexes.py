"""Database indexes for Commera's storefront, cart, checkout, and admin hot paths.
Scoped exclusively to Commera-owned tables so bench migrate never runs long ALTERs on core ERPNext tables."""

import frappe

# (doctype, columns, index_name)
PERFORMANCE_INDEXES: tuple[tuple[str, list[str], str], ...] = (
	# Storefront catalog, PDP, and sibling options on Style Attribute Variant
	("Style Attribute Variant", ["is_published", "route"], "idx_sav_pub_route"),
	("Style Attribute Variant", ["is_published", "item_group"], "idx_sav_pub_group"),
	("Style Attribute Variant", ["configurator", "is_published"], "idx_sav_config_pub"),
	("Style Attribute Variant", ["item_style"], "idx_sav_item_style"),
	# Variant size lookups (cart, orders, inventory, PDP, listing filters)
	("Color Size Item", ["parenttype", "item_code"], "idx_csi_parenttype_item"),
	("Color Size Item", ["parenttype", "parent", "item_code", "size"], "idx_csi_cover_parent_item_size"),
	("Product Collection", ["parenttype", "parentfield", "parent", "item_group"], "idx_pc_cover"),
	("Collection Product", ["parenttype", "parent", "product"], "idx_cp_cover"),
	# Product reviews (storefront PDP + own review lookup)
	("Product Review", ["variant", "is_published", "creation"], "idx_pr_variant_pub_creation"),
	("Product Review", ["variant", "owner"], "idx_pr_variant_owner"),
	# Discounts & navigation
	("Commera Discount", ["enabled", "method"], "idx_cd_enabled_method"),
	("Commera Collection", ["enabled", "route_slug"], "idx_ec_enabled_slug"),
	("Commera Collection Item Group", ["item_group"], "idx_ecig_item_group"),
	# Checkout & cart lookups
	("Gateway Payment Request", ["ref_doctype", "ref_docname", "status"], "idx_gpr_ref_status"),
	("Commera Cart", ["user", "modified"], "idx_cc_user_modified"),
	("Commera Cart", ["cart_key", "modified"], "idx_cc_key_modified"),
	# Storefront analytics funnels, landing pages, traffic/device splits & order attribution
	("Storefront Analytics Event", ["creation", "event", "session_id"], "idx_sae_cr_ev_sess"),
	(
		"Storefront Analytics Event",
		["creation", "event", "utm_source", "session_id", "path"],
		"idx_sae_cr_ev_utm_sess_path",
	),
	(
		"Storefront Analytics Event",
		["event", "creation", "session_id", "path"],
		"idx_sae_ev_cr_sess_path",
	),
	(
		"Storefront Analytics Event",
		["creation", "event", "device", "session_id"],
		"idx_sae_cr_ev_dev_sess",
	),
	(
		"Storefront Analytics Event",
		["event", "creation", "item_code"],
		"idx_sae_ev_cr_item",
	),
	(
		"Storefront Analytics Event",
		["creation", "utm_source", "utm_medium", "utm_campaign", "event", "session_id", "value"],
		"idx_sae_cr_utm_ev_sess_val",
	),
	("Storefront Analytics Event", ["order_id"], "idx_sae_order_id"),
	# Gift cards (refunds, analytics windows, and shopper wallet lookups)
	(
		"Commera Gift Card Transaction",
		["reference_doctype", "reference_name", "transaction_type"],
		"idx_cgct_ref_type",
	),
	("Commera Gift Card Transaction", ["payment_entry"], "idx_cgct_payment_entry"),
	("Commera Gift Card Transaction", ["transaction_type", "processed_at"], "idx_cgct_type_processed"),
	("Commera Gift Card", ["purchaser_email"], "idx_cgc_purchaser_email"),
)


def ensure_performance_indexes():
	"""Idempotently create hot-path indexes for Commera tables that exist on this site."""
	for doctype, columns, index_name in PERFORMANCE_INDEXES:
		if not frappe.db.table_exists(doctype):
			continue
		missing = [col for col in columns if not frappe.db.has_column(doctype, col)]
		if missing:
			frappe.logger("commera").warning(
				"Skipping index %s on %s: missing column(s) %s", index_name, doctype, ", ".join(missing)
			)
			continue
		frappe.db.add_index(doctype, columns, index_name=index_name)
