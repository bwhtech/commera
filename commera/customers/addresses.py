import re
from functools import lru_cache

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_address_display
from frappe.geo.country_info import get_all
from frappe.utils import cstr
from frappe.utils.data import strip_html

from commera.checkout.guest import is_guest
from commera.customers.party import get_party
from commera.plugins.fields import get_plugin_fieldnames


def get_untranslated_address_name(address):
	# Frappe translates Address type suffixes during autoname; identifiers must stay stable.
	suffix = f"-{address.address_type}-{frappe.generate_hash(length=10)}"
	return f"{address.address_title[: frappe.db.VARCHAR_LEN - len(suffix)]}{suffix}"


def get_address_lines(address_display):
	"""ERPNext builds address_display as HTML; the dashboard renders plain text, so <br> tags leak."""
	if not address_display:
		return None

	lines = [
		strip_html(part).strip()
		for part in re.split(r"<br\s*/?>", cstr(address_display), flags=re.IGNORECASE)
	]
	return "\n".join(line for line in lines if line) or None


def get_addresses(party=None, address_type="Billing"):
	if not party:
		party = get_party()
	addresses = get_address_docs(party=party)
	return format_addresses(addresses, address_type)


def format_addresses(addresses, address_type):
	return [
		{
			"name": address.name,
			"title": address.address_title,
			"recipient_name": address.get("recipient_name"),
			"display": ", ".join(
				[
					part
					for part in [
						address.get("address_line1", ""),
						address.get("address_line2", ""),
						address.get("city", ""),
						address.get("state", ""),
						address.get("country", ""),
						address.get("pincode", ""),
						f"Phone: {address.get('phone')}" if address.get("phone") else "",
					]
					if part
				]
			),
		}
		for address in addresses
		if address.address_type == address_type
	]


@lru_cache(maxsize=2)
def get_country_list():
	country_list = get_all()
	country_list = [
		{
			"name": country,
			"code": details.get("code", "code"),
			"isd": details.get("isd", "isd"),
		}
		for country, details in country_list.items()
	]

	return country_list


ADDRESS_TYPES = ("Billing", "Shipping")
CHECKOUT_ADDRESS_TITLE_PREFIX = "Shop {} Address - "


def is_shoppers_address(address_name: str) -> bool:
	"""Linked to the session shopper's Customer, which also covers addresses their guest checkouts filed."""
	party = get_party(create=False)
	return bool(
		party
		and frappe.db.exists(
			"Dynamic Link",
			{
				"parenttype": "Address",
				"parent": address_name,
				"link_doctype": party.doctype,
				"link_name": party.name,
			},
		)
	)


def validate_address_links(doc, method=None):
	"""Website users may change only their own party's addresses, and link them only to that party.
	Checkout files a guest's address with `ignore_permissions`, so a guest never saves one directly."""
	if doc.flags.ignore_permissions:
		return
	if is_guest():
		frappe.throw(_("You can change only your own addresses."), frappe.PermissionError)
	user = frappe.session.user
	if frappe.get_cached_value("User", user, "user_type") != "Website User":
		return
	party = get_party(user, create=False)
	own_link = (party.doctype, party.name) if party else None
	previous = doc.get_doc_before_save()
	previous_links = previous.links if previous else []
	if previous:
		owns_previous = (
			bool(own_link and own_link in {(link.link_doctype, link.link_name) for link in previous_links})
			if previous_links
			else previous.owner == user
		)
		if not owns_previous:
			frappe.throw(_("You can change only your own addresses."), frappe.PermissionError)
	existing_links = {(link.name, link.link_doctype, link.link_name) for link in previous_links}
	if any(
		(link.link_doctype, link.link_name) != own_link
		and (link.name, link.link_doctype, link.link_name) not in existing_links
		for link in doc.links
	):
		frappe.throw(_("You can link an address only to your own account."), frappe.PermissionError)


def get_address_docs(party=None):
	# A guest may be booked to an existing customer, whose saved addresses are not theirs to see.
	if is_guest():
		return []
	if not party:
		party = get_party()
	if not party:
		return []

	address_names = frappe.get_all(
		"Dynamic Link",
		filters={
			"parenttype": "Address",
			"link_doctype": party.doctype,
			"link_name": party.name,
		},
		pluck="parent",
	)

	if not address_names:
		return []

	addresses = frappe.get_all(
		"Address",
		filters={"name": ("in", address_names)},
		fields=[
			"name",
			"address_title",
			"address_type",
			"address_line1",
			"address_line2",
			"city",
			"state",
			"country",
			"pincode",
			"phone",
			"email_id",
			"is_primary_address",
			"is_shipping_address",
			*get_plugin_fieldnames("Address"),
		],
	)

	for address in addresses:
		address["display"] = get_address_display(address)
		address["recipient_name"] = get_recipient_name(address, party)

	return addresses


def get_checkout_address_title(address_type: str, party_name: str) -> str:
	prefix = CHECKOUT_ADDRESS_TITLE_PREFIX.format(address_type)
	return prefix + party_name[: frappe.db.VARCHAR_LEN - len(prefix)]


def get_recipient_name(address, party=None) -> str | None:
	"""Checkout titles an address after its Customer; show that Customer's name, not the title."""
	title = (address.get("address_title") or "").strip()
	for address_type in ADDRESS_TYPES:
		prefix = CHECKOUT_ADDRESS_TITLE_PREFIX.format(address_type)
		if not title.startswith(prefix):
			continue
		# Shoppers can type any title; only the shopper's own Customer name is read for it.
		if party and title == get_checkout_address_title(address_type, party.name):
			return party.get("customer_name") or party.name
		return title.removeprefix(prefix)
	return title or None


def is_party_address(party_name: str | None, address_name: str | None) -> bool:
	if not party_name or not address_name:
		return False
	return bool(
		frappe.db.exists(
			"Dynamic Link",
			{
				"parenttype": "Address",
				"parent": address_name,
				"link_doctype": "Customer",
				"link_name": party_name,
			},
		)
	)
