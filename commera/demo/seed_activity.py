"""Seeds realistic customers, GST orders, wholesale quotes, product reviews, and storefront analytics."""

from __future__ import annotations

import frappe
from frappe.utils import add_days, flt, nowdate

from commera.b2b.quotes import send_admin_quote, submit_quote_request
from commera.demo import (
	DEMO_BUYER_GSTIN_DL,
	DEMO_BUYER_GSTIN_MH,
	DEMO_SHOPPER_USER,
	DEMO_WHOLESALE_PRICE_LIST,
	DEMO_WHOLESALE_USER,
)
from commera.demo.catalog_data import SEEDED_REVIEWS
from commera.install_analytics_demo_data import install_analytics_demo_data
from commera.sdk import STORE_ORDER_TYPE
from commera.taxes.regional import india

RETAIL_CUSTOMERS = (
	{
		"name": "Ananya Rao",
		"email": DEMO_SHOPPER_USER,
		"phone": "+91 98000 00101",
		"addresses": (
			{
				"title": "Ananya Rao — Bengaluru",
				"line1": "18, 12th Main Road, Indiranagar",
				"city": "Bengaluru",
				"state": "Karnataka",
				"pincode": "560038",
				"primary": 1,
				"shipping": 1,
			},
			{
				"title": "Ananya Rao — Mumbai Studio",
				"line1": "402, Pali Hill Terrace, Bandra West",
				"city": "Mumbai",
				"state": "Maharashtra",
				"pincode": "400050",
				"primary": 0,
				"shipping": 0,
			},
		),
	},
	{
		"name": "Rohan Deshmukh",
		"email": "rohan.deshmukh@example.com",
		"phone": "+91 98000 00102",
		"addresses": (
			{
				"title": "Rohan Deshmukh — Pune",
				"line1": "14, Lane 7, Koregaon Park",
				"city": "Pune",
				"state": "Maharashtra",
				"pincode": "411001",
				"primary": 1,
				"shipping": 1,
			},
		),
	},
	{
		"name": "Meera Nair",
		"email": "meera.nair@example.com",
		"phone": "+91 98000 00103",
		"addresses": (
			{
				"title": "Meera Nair — Bengaluru",
				"line1": "91, Lavelle Road, Shanthala Nagar",
				"city": "Bengaluru",
				"state": "Karnataka",
				"pincode": "560001",
				"primary": 1,
				"shipping": 1,
			},
		),
	},
	{
		"name": "Kabir Malhotra",
		"email": "kabir.malhotra@example.com",
		"phone": "+91 98000 00104",
		"addresses": (
			{
				"title": "Kabir Malhotra — New Delhi",
				"line1": "B-24, Hauz Khas Enclave",
				"city": "New Delhi",
				"state": "Delhi",
				"pincode": "110016",
				"primary": 1,
				"shipping": 1,
			},
		),
	},
	{
		"name": "Devika Iyer",
		"email": "devika.iyer@example.com",
		"phone": "+91 98000 00105",
		"addresses": (
			{
				"title": "Devika Iyer — Chennai",
				"line1": "22, Khader Nawaz Khan Road, Nungambakkam",
				"city": "Chennai",
				"state": "Tamil Nadu",
				"pincode": "600006",
				"primary": 1,
				"shipping": 1,
			},
		),
	},
)

B2B_CUSTOMERS = (
	{
		"name": "Malabar House Hospitality Pvt. Ltd.",
		"portal_user": DEMO_WHOLESALE_USER,
		"b2b_status": "Approved",
		"notes": "Boutique heritage hotels in Kochi & Mumbai — quarterly textile and coffee replenishment.",
		"gstin": DEMO_BUYER_GSTIN_MH,
		"address": {
			"title": "Malabar House — Mumbai Procurement",
			"line1": "3rd Floor, Ballard Estate Chambers, Fort",
			"city": "Mumbai",
			"state": "Maharashtra",
			"pincode": "400001",
		},
	},
	{
		"name": "Kala Ghoda Design Collective",
		"portal_user": None,
		"b2b_status": "Approved",
		"notes": "Curated concept store stocking stoneware, brassware, and seasonal linen edits.",
		"gstin": DEMO_BUYER_GSTIN_DL,
		"address": {
			"title": "Kala Ghoda Collective — Mehrauli",
			"line1": "One Style Mile, Kalka Das Marg, Mehrauli",
			"city": "New Delhi",
			"state": "Delhi",
			"pincode": "110030",
		},
	},
	{
		"name": "Verandah Living Co.",
		"portal_user": None,
		"b2b_status": "Pending",
		"notes": "Requesting wholesale access for our upcoming Jaipur flagship café and retail studio.",
		"gstin": None,
		"address": {
			"title": "Verandah Living — Jaipur",
			"line1": "C-48, Prithviraj Road, C-Scheme",
			"city": "Jaipur",
			"state": "Rajasthan",
			"pincode": "302001",
		},
	},
)


def seed_demo_activity(company: str, warehouse: str):
	addr_map = seed_customers()
	seed_gst_orders(company, warehouse, addr_map)
	seed_wholesale_quotes()
	seed_reviews()
	seed_analytics()


def _ensure_customer_group(name: str):
	if frappe.db.exists("Customer Group", name):
		return
	parent = frappe.db.get_value("Customer Group", {"is_group": 1}, "name") or "All Customer Groups"
	frappe.get_doc({"doctype": "Customer Group", "customer_group_name": name, "parent_customer_group": parent}).insert(
		ignore_permissions=True
	)


def _upsert_address(customer: str, spec: dict, gstin: str | None = None) -> str:
	existing = frappe.db.get_value("Address", {"address_title": spec["title"]}, "name")
	addr = frappe.get_doc("Address", existing) if existing else frappe.new_doc("Address")
	addr.update(
		{
			"address_title": spec["title"],
			"address_type": "Billing",
			"address_line1": spec["line1"],
			"city": spec["city"],
			"state": spec["state"],
			"country": "India",
			"pincode": spec["pincode"],
			"is_primary_address": spec.get("primary", 1),
			"is_shipping_address": spec.get("shipping", 1),
			"gstin": gstin or "",
			"gst_category": "Registered Regular" if gstin else "Unregistered",
		}
	)
	if not any(row.link_doctype == "Customer" and row.link_name == customer for row in addr.links):
		addr.append("links", {"link_doctype": "Customer", "link_name": customer})
	addr.save(ignore_permissions=True)
	return addr.name


def _upsert_retail_customer(spec: dict) -> list[str]:
	name = spec["name"]
	cust = frappe.get_doc("Customer", name) if frappe.db.exists("Customer", name) else frappe.new_doc("Customer")
	cust.update(
		{
			"customer_name": name,
			"customer_type": "Individual",
			"customer_group": "Individual",
			"territory": "India",
			"default_currency": "INR",
			"gst_category": "Unregistered",
		}
	)
	if spec["email"] == DEMO_SHOPPER_USER and not any(row.user == DEMO_SHOPPER_USER for row in cust.portal_users):
		cust.append("portal_users", {"user": DEMO_SHOPPER_USER})
	cust.save(ignore_permissions=True)

	_upsert_contact(name, spec["email"], spec["phone"])
	return [_upsert_address(cust.name, addr) for addr in spec["addresses"]]


def _upsert_b2b_customer(spec: dict) -> str:
	name = spec["name"]
	cust = frappe.get_doc("Customer", name) if frappe.db.exists("Customer", name) else frappe.new_doc("Customer")
	cust.update(
		{
			"customer_name": name,
			"customer_type": "Company",
			"customer_group": "Commercial",
			"territory": "India",
			"default_currency": "INR",
			"gst_category": "Registered Regular" if spec.get("gstin") else "Unregistered",
			"gstin": spec.get("gstin") or "",
			"commera_b2b_status": spec["b2b_status"],
			"commera_b2b_company_name": name,
			"commera_b2b_notes": spec["notes"],
			"commera_b2b_price_list": DEMO_WHOLESALE_PRICE_LIST if spec["b2b_status"] == "Approved" else "",
		}
	)
	if spec["portal_user"] and not any(row.user == spec["portal_user"] for row in cust.portal_users):
		cust.append("portal_users", {"user": spec["portal_user"]})
	cust.save(ignore_permissions=True)

	if spec["portal_user"]:
		_upsert_contact(name, spec["portal_user"], "+91 22 6123 4500")
	return _upsert_address(cust.name, spec["address"], gstin=spec.get("gstin"))


def _upsert_contact(customer: str, email: str, phone: str):
	existing = frappe.db.get_value("Contact", {"email_id": email}, "name")
	contact = frappe.get_doc("Contact", existing) if existing else frappe.new_doc("Contact")
	contact.first_name = customer.split()[0]
	contact.email_id = email
	contact.mobile_no = phone
	if not any(row.email_id == email for row in contact.email_ids):
		contact.append("email_ids", {"email_id": email, "is_primary": 1})
	if not any(row.link_doctype == "Customer" and row.link_name == customer for row in contact.links):
		contact.append("links", {"link_doctype": "Customer", "link_name": customer})
	contact.save(ignore_permissions=True)


def seed_customers() -> dict[str, str]:
	_ensure_customer_group("Individual")
	_ensure_customer_group("Commercial")
	addr_map: dict[str, str] = {}
	for spec in RETAIL_CUSTOMERS:
		addrs = _upsert_retail_customer(spec)
		addr_map[spec["name"]] = addrs[0]
	for spec in B2B_CUSTOMERS:
		addr_map[spec["name"]] = _upsert_b2b_customer(spec)
	return addr_map


def _pick_sku(template_title: str, index: int = 0) -> str:
	skus = frappe.get_all(
		"Item",
		filters={"variant_of": template_title, "disabled": 0},
		pluck="name",
		order_by="name asc",
	)
	if not skus:
		return template_title
	return skus[index % len(skus)]


def _create_gst_order(
	company: str,
	warehouse: str,
	customer: str,
	address: str,
	days_ago: int,
	items_spec: list[tuple[str, int]],
	*,
	price_list: str = "Standard Selling",
	fulfil: bool = True,
	invoice: bool = True,
	po_no: str | None = None,
):
	tx_date = add_days(nowdate(), -days_ago)
	so = frappe.new_doc("Sales Order")
	so.update(
		{
			"customer": customer,
			"company": company,
			"order_type": STORE_ORDER_TYPE,
			"transaction_date": tx_date,
			"delivery_date": add_days(tx_date, 4),
			"selling_price_list": price_list,
			"currency": "INR",
			"set_warehouse": warehouse,
			"customer_address": address,
			"shipping_address_name": address,
			"po_no": po_no or "",
		}
	)
	if price_list == DEMO_WHOLESALE_PRICE_LIST:
		so.commera_is_wholesale = 1
		so.commera_b2b_po_no = po_no or ""

	for sku, qty in items_spec:
		rate = flt(
			frappe.db.get_value("Item Price", {"item_code": sku, "price_list": price_list}, "price_list_rate")
		) or 1499.0
		so.append("items", {"item_code": sku, "qty": qty, "rate": rate, "warehouse": warehouse})

	# Let India Compliance resolve CGST+SGST (Karnataka) vs IGST (Maharashtra/Delhi/Tamil Nadu).
	so.set_missing_values()
	india.apply_gst_details(so)
	so.calculate_taxes_and_totals()
	so.insert(ignore_permissions=True)
	so.submit()

	if invoice:
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

		si = make_sales_invoice(so.name)
		si.posting_date = tx_date
		si.set_posting_time = 1
		si.insert(ignore_permissions=True)
		si.submit()

	if fulfil:
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

		dn = make_delivery_note(so.name)
		dn.posting_date = add_days(tx_date, 1)
		dn.set_posting_time = 1
		dn.insert(ignore_permissions=True)
		dn.submit()


def seed_gst_orders(company: str, warehouse: str, addr_map: dict[str, str]):
	if frappe.db.count("Sales Order", {"company": company, "order_type": STORE_ORDER_TYPE}) >= 8:
		return

	orders = (
		# Intra-state Karnataka (CGST + SGST)
		("Ananya Rao", 1, [(_pick_sku("Handloom Linen Overshirt", 0), 1), (_pick_sku("Chikmagalur Single-Estate Coffee", 1), 2)], "Standard Selling", False, True, None),
		("Meera Nair", 3, [(_pick_sku("Full-Grain Leather Studio Tote", 0), 1), (_pick_sku("Mysore Sandalwood & Vetiver Body Oil", 0), 1)], "Standard Selling", True, True, None),
		("Ananya Rao", 8, [(_pick_sku("Studio Stoneware Pour-Over Set", 0), 1), (_pick_sku("Hand-Hammered Brass Espresso Tamper", 0), 1)], "Standard Selling", True, True, None),
		# Inter-state Maharashtra / Delhi / Tamil Nadu (IGST)
		("Rohan Deshmukh", 2, [(_pick_sku("Organic Khadi Camp Collar Shirt", 1), 2), (_pick_sku("Heavyweight Combed Cotton Tee", 0), 2)], "Standard Selling", False, True, None),
		("Kabir Malhotra", 5, [(_pick_sku("Waxed Canvas Weekend Duffle", 0), 1), (_pick_sku("First-Flush Darjeeling Loose Leaf Tea", 1), 2)], "Standard Selling", True, True, None),
		("Devika Iyer", 11, [(_pick_sku("Relaxed Cotton Poplin Midi Dress", 0), 1), (_pick_sku("Hand-Loomed Waffle Throw Blanket", 1), 1)], "Standard Selling", True, True, None),
		# Wholesale B2B orders (IGST + Wholesale Selling price list + PO number)
		("Malabar House Hospitality Pvt. Ltd.", 4, [(_pick_sku("Studio Stoneware Pour-Over Set", 0), 12), (_pick_sku("Chikmagalur Single-Estate Coffee", 2), 15)], DEMO_WHOLESALE_PRICE_LIST, True, True, "PO-MHH-2026-041"),
		("Kala Ghoda Design Collective", 9, [(_pick_sku("Handloom Linen Overshirt", 1), 10), (_pick_sku("Full-Grain Leather Studio Tote", 1), 6)], DEMO_WHOLESALE_PRICE_LIST, True, True, "PO-KGDC-2026-118"),
	)
	for customer, days_ago, items, pl, fulfil, inv, po_no in orders:
		_create_gst_order(
			company,
			warehouse,
			customer,
			addr_map[customer],
			days_ago,
			items,
			price_list=pl,
			fulfil=fulfil,
			invoice=inv,
			po_no=po_no,
		)


def seed_wholesale_quotes():
	if frappe.db.count("Quotation", {"commera_is_b2b_quote": 1}) >= 2:
		return

	prev_user = frappe.session.user
	try:
		frappe.set_user(DEMO_WHOLESALE_USER)
		# Quote 1: Requested (waiting for merchant to price & send in /commera/quotes)
		submit_quote_request(
			lines=[
				{"item_code": _pick_sku("Hand-Loomed Waffle Throw Blanket", 0), "qty": 20},
				{"item_code": _pick_sku("Mysore Sandalwood & Vetiver Body Oil", 1), "qty": 30},
			],
			po_no="PO-MHH-2026-089",
			needed_by=add_days(nowdate(), 21),
			buyer_note="Guest room refresh for our Fort Kochi wing — can we include complimentary freight?",
			clear_cart=False,
		)

		# Quote 2: Sent by merchant (ready for Wholesale Buyer to review & pay in /account/quotes!)
		q2 = submit_quote_request(
			lines=[
				{"item_code": _pick_sku("Studio Stoneware Pour-Over Set", 1), "qty": 10},
				{"item_code": _pick_sku("Hand-Hammered Brass Espresso Tamper", 0), "qty": 8},
				{"item_code": _pick_sku("Chikmagalur Single-Estate Coffee", 2), "qty": 12},
			],
			po_no="PO-MHH-2026-092",
			needed_by=add_days(nowdate(), 14),
			buyer_note="Roastery bar equipment order for Malabar House Mumbai café opening.",
			clear_cart=False,
		)
	finally:
		frappe.set_user(prev_user)

	send_admin_quote(
		q2["name"],
		shipping_charge=0,
		valid_till=add_days(nowdate(), 30),
		merchant_note="Includes complimentary freight & GST tax invoice billed to your Maharashtra GSTIN.",
	)


def _ensure_reviewer_user(full_name: str) -> str:
	if full_name == "Ananya Rao":
		return DEMO_SHOPPER_USER
	slug = frappe.scrub(full_name).replace("_", ".")
	email = f"{slug}@example.com"
	if not frappe.db.exists("User", email):
		parts = full_name.split(None, 1)
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": parts[0],
				"last_name": parts[1] if len(parts) > 1 else "",
				"enabled": 1,
				"user_type": "Website User",
				"send_welcome_email": 0,
			}
		)
		user.append("roles", {"role": "Customer"})
		user.insert(ignore_permissions=True)
	return email


def _insert_review(template: str, reviewer: str, rating: int, title: str, comment: str):
	variant = frappe.db.get_value("Style Attribute Variant", {"item_style": template, "is_published": 1}, "name")
	if not variant:
		return
	owner_email = _ensure_reviewer_user(reviewer)
	if frappe.db.exists("Product Review", {"variant": variant, "owner": owner_email}):
		return
	prev_user = frappe.session.user
	try:
		frappe.set_user(owner_email)
		doc = frappe.new_doc("Product Review")
		doc.update(
			{
				"variant": variant,
				"item_style": template,
				"rating": rating,
				"review_title": title,
				"comment": comment,
				"verified_purchase": 1,
				"is_published": 1,
			}
		)
		doc.insert(ignore_permissions=True)
	finally:
		frappe.set_user(prev_user)


def seed_reviews():
	for template, reviewer, rating, title, comment in SEEDED_REVIEWS:
		_insert_review(template, reviewer, rating, title, comment)


def seed_analytics():
	if frappe.db.count("Storefront Analytics Event") >= 500:
		return
	try:
		install_analytics_demo_data(confirm_production=1)
	except Exception:
		frappe.log_error(title="Kora & Loom demo analytics seed skipped")
