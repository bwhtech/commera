"""The Customer and Contact behind a shopper's sign-in."""

import frappe
import frappe.defaults
from frappe.contacts.doctype.contact.contact import get_contact_name
from frappe.query_builder import DocType
from frappe.utils import cstr, get_fullname
from frappe.utils.nestedset import get_root_of

from commera.platform.db import latest_committed_reads
from commera.platform.session import system_user_session
from commera.storefront.cache import bump_party


def _get_default_territory() -> str:
	return frappe.db.get_single_value("Selling Settings", "territory") or get_root_of("Territory")


def get_default_customer_group() -> str:
	"""Resolve a leaf Customer Group for storefront party creation."""
	# get_root_of() is wrong here: the Customer Group root is is_group=1 and Customer rejects a group.
	configured = frappe.db.get_single_value("Selling Settings", "customer_group") or frappe.db.get_default(
		"customer_group"
	)
	if configured and not frappe.db.get_value("Customer Group", configured, "is_group"):
		return configured

	leaf_group = frappe.get_all(
		"Customer Group", filters={"is_group": 0}, order_by="lft", limit=1, pluck="name"
	)
	return leaf_group[0] if leaf_group else ""


def get_user_email(user: str | None = None) -> str:
	user = user or frappe.session.user
	if not user or user == "Guest":
		return user
	return frappe.db.get_value("User", user, "email") or user


def get_user_by_email(email: str | None) -> str | None:
	if not email:
		return None
	return frappe.db.get_value("User", {"email": email}, "name") or frappe.db.exists("User", email)


def _create_party_for_user(user: str):
	email = get_user_email(user)
	customer, contact = create_party(email, get_fullname(user) or email, portal_user=user)
	return customer


def create_party(
	email: str,
	customer_name: str,
	portal_user: str | None = None,
	*,
	first_name: str | None = None,
	last_name: str | None = None,
):
	customer = frappe.new_doc("Customer")
	customer_group = get_default_customer_group()
	customer.update(
		{
			"customer_name": customer_name,
			"customer_type": "Individual",
			"customer_group": customer_group,
			"territory": _get_default_territory(),
		}
	)
	customer.flags.ignore_mandatory = True
	customer.insert(ignore_permissions=True, set_name=get_unreserved_customer_name(customer_name))
	if portal_user:
		add_portal_user_after_linking_contacts(customer, portal_user)

	contact = frappe.new_doc("Contact")
	contact_fields = {
		"first_name": first_name if first_name is not None else customer_name,
		"email_ids": [{"email_id": email, "is_primary": 1}],
	}
	if last_name:
		contact_fields["last_name"] = last_name
	contact.update(contact_fields)
	contact.append("links", {"link_doctype": "Customer", "link_name": customer.name})
	contact.flags.ignore_mandatory = True
	contact.insert(ignore_permissions=True, set_name=get_long_contact_name(contact))

	return customer, contact


def get_unreserved_name(doctype: str, name: str) -> str:
	return f"{doctype} {name}" if name == doctype or name.startswith(f"New {doctype}") else name


def get_unreserved_customer_name(customer_name: str) -> str | None:
	customer_name = cstr(customer_name).strip()
	unreserved = get_unreserved_name("Customer", customer_name)
	if (
		unreserved == customer_name
		or frappe.defaults.get_global_default("cust_master_name") != "Customer Name"
	):
		return None
	suffix = f"-{frappe.generate_hash(length=10)}"
	return unreserved[: frappe.db.VARCHAR_LEN - len(suffix)] + suffix


def get_long_contact_name(contact) -> str | None:
	contact.autoname()
	if len(contact.name) <= frappe.db.VARCHAR_LEN:
		return None
	suffix = f"-{frappe.generate_hash(length=10)}"
	return contact.name[: frappe.db.VARCHAR_LEN - len(suffix)] + suffix


def add_portal_user_after_linking_contacts(customer, user: str):
	email = get_user_email(user)
	contact, contact_email = DocType("Contact"), DocType("Contact Email")
	contact_names = (
		frappe.qb.from_(contact)
		.left_join(contact_email)
		.on(contact_email.parent == contact.name)
		.select(contact.name)
		.distinct()
		.where((contact.user == user) | (contact.email_id == email) | (contact_email.email_id == email))
		.run(pluck=True)
	)
	with latest_committed_reads():
		for contact_name in contact_names:
			contact_doc = frappe.get_doc("Contact", contact_name, for_update=True)
			if not contact_doc.has_link("Customer", customer.name):
				contact_doc.append("links", {"link_doctype": "Customer", "link_name": customer.name})
				contact_doc.save(ignore_permissions=True)

	customer.append("portal_users", {"user": user})
	customer.save(ignore_permissions=True)


def get_customer_contact(email: str) -> tuple[str, str] | None:
	"""The Customer an email already belongs to, and the Contact that links them."""
	contact_names = frappe.get_all(
		"Contact Email", filters={"email_id": email, "parenttype": "Contact"}, pluck="parent"
	)
	if not contact_names:
		return None

	links = frappe.get_all(
		"Dynamic Link",
		filters={"parenttype": "Contact", "parent": ("in", contact_names), "link_doctype": "Customer"},
		fields=["link_name", "parent"],
		limit=1,
	)
	return (links[0].link_name, links[0].parent) if links else None


def clear_user_party_cache(*_args, **_kwargs):
	bump_party()


def get_cached_portal_customer(user: str | None) -> str | None:
	if not user:
		return None
	from commera.storefront.cache import get_epoch_cached

	customer = get_epoch_cached(
		"portal_customer",
		user,
		("party",),
		lambda: frappe.db.get_value("Portal User", {"user": user}, "parent") or "",
		ttl=300,
	)
	return customer or None


def get_existing_party_ref(user: str) -> list:
	"""The same account as checkout, without creating a Customer or linking a shopper on a read."""
	from commera.storefront.cache import get_epoch_cached

	return get_epoch_cached(
		"user_party", user, ("party",), lambda: _resolve_existing_party_ref(user), ttl=300
	)


def get_party(user=None, create: bool = True):
	"""The shopper's Customer. Without `create`, None when they have none yet."""
	if not user:
		user = frappe.session.user

	if user == "Guest":
		raise frappe.PermissionError

	cached = get_existing_party_ref(user)
	if cached:
		party_doctype, party_name, needs_portal_link = cached
		try:
			party_doc = frappe.get_cached_doc(party_doctype, party_name)
			if needs_portal_link:
				_ensure_portal_user(party_doc, user)
			return party_doc
		except frappe.DoesNotExistError:
			# Stale cached ref: re-resolve uncached before creating a new party.
			bump_party()
			fresh = _resolve_existing_party_ref(user)
			if fresh:
				party_doctype, party_name, needs_portal_link = fresh
				party_doc = frappe.get_cached_doc(party_doctype, party_name)
				if needs_portal_link:
					_ensure_portal_user(party_doc, user)
				return party_doc

	return _create_party_for_user(user) if create else None


def _ensure_portal_user(party_doc, user: str) -> None:
	if frappe.db.exists("Portal User", {"parent": party_doc.name, "user": user}):
		return
	party_doc.append("portal_users", {"user": user})
	party_doc.flags.ignore_mandatory = True
	# Customer.on_update rewrites the primary Contact, which the shopper cannot write.
	with system_user_session():
		party_doc.save()


def _resolve_existing_party_ref(user: str) -> list:
	"""Pure read-only lookup returning `[doctype, name, needs_portal_link]` or `[]`."""
	contact_name = get_contact_name(get_user_email(user))
	if contact_name:
		contact = frappe.get_cached_doc("Contact", contact_name)
		link = next(
			(l for l in contact.links if l.link_doctype in {"Customer", "Supplier"}),
			None,
		)
		if link and frappe.db.exists(link.link_doctype, link.link_name):
			needs_portal_link = not frappe.db.exists("Portal User", {"parent": link.link_name, "user": user})
			# A Contact may outlive a buyer's membership. Never re-enrol them in a wholesale account by email.
			if not (
				needs_portal_link
				and link.link_doctype == "Customer"
				and frappe.get_cached_value("Customer", link.link_name, "commera_b2b_status")
			):
				return [link.link_doctype, link.link_name, needs_portal_link]

	if portal_party := frappe.db.get_value("Portal User", {"user": user}, "parent"):
		if frappe.db.exists("Customer", portal_party):
			return ["Customer", portal_party, False]

	return []
