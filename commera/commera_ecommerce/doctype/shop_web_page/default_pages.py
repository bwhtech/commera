# Copyright (c) 2026, company@bwhstudios.com and contributors

import frappe
from frappe.query_builder.functions import Lower
from frappe.utils.data import escape_html

from commera.commera_ecommerce.doctype.shop_web_page.shop_web_page import DOCTYPE

TEMPLATE_NOTE = (
	"<p><em>This is a template. Replace every [bracketed] placeholder with your store's details, "
	"check it against the rules where you sell, then publish it.</em></p>"
)

PRIVACY_POLICY = """
<h2>Who we are</h2>
<p>{store_name} ("we", "us") runs this online store at [website address].</p>
<h2>What we collect</h2>
<p>When you place an order or create an account, we collect your name, email address, phone number,
and shipping and billing addresses. [List anything else you collect.]</p>
<h2>How we use it</h2>
<p>We use your details to process and deliver your orders and to contact you about them.
[Describe any marketing emails or messages you send.]</p>
<h2>Who we share it with</h2>
<p>We share only what is needed with our payment provider [payment provider] and our delivery partners
[courier names]. We do not sell your data.</p>
<h2>How long we keep it</h2>
<p>[How long you keep order and account details.]</p>
<h2>Your rights</h2>
<p>You can ask to see, correct or delete your details by writing to [contact email].</p>
<h2>Contact us</h2>
<p>{store_name}, [business address], [contact email]</p>
<p>Last updated: [date]</p>
"""

RETURN_POLICY = """
<h2>Returns</h2>
<p>You can return most items within [number] days of delivery. Items must be unused and in their
original packaging, with tags attached.</p>
<h2>Items we cannot take back</h2>
<p>[For example: personalised items, perishable goods, innerwear or gift cards.]</p>
<h2>How to start a return</h2>
<p>Email [contact email] with your order number and the items you want to return. We reply with the
return address and the next steps within [number] business days.</p>
<h2>Refunds</h2>
<p>Once we receive and check the item, we refund your original payment method within [number] business
days. [Say who pays for return shipping.]</p>
<h2>Damaged or wrong items</h2>
<p>If an item arrives damaged or is not what you ordered, write to [contact email] within [number] days
of delivery and we will replace or refund it.</p>
<h2>Exchanges</h2>
<p>[Say whether you offer exchanges, and how.]</p>
<h2>Contact us</h2>
<p>{store_name}, [contact email], [phone number]</p>
"""

DEFAULT_PAGES = {
	"privacy-policy": ("Privacy Policy", PRIVACY_POLICY),
	"return-policy": ("Return Policy", RETURN_POLICY),
}


def add_default_pages():
	page_table = frappe.qb.DocType(DOCTYPE)
	routes = list(DEFAULT_PAGES)
	if frappe.db.db_type in ("postgres", "sqlite"):
		titles = [title.lower() for title, _body in DEFAULT_PAGES.values()]
		matches = Lower(page_table.route).isin(routes) | Lower(page_table.name).isin(titles)
	else:
		titles = [title for title, _body in DEFAULT_PAGES.values()]
		matches = page_table.route.isin(routes) | page_table.name.isin(titles)
	existing = (
		frappe.qb.from_(page_table).select(page_table.name, page_table.route).where(matches).run(as_dict=True)
	)
	taken = {row.route.lower() for row in existing if row.route} | {row.name.lower() for row in existing}
	store_name = escape_html(frappe.db.get_single_value("Commera Settings", "store_name") or "[Store name]")

	for route, (title, body) in DEFAULT_PAGES.items():
		if route in taken or title.lower() in taken:
			continue
		page = frappe.new_doc(DOCTYPE)
		page.name = title
		page.route = route
		page.published = 0
		page.content = TEMPLATE_NOTE + body.format(store_name=store_name)
		page.insert(ignore_permissions=True)
