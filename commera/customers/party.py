"""The Customer and Contact behind a shopper's sign-in."""

from contextlib import contextmanager

import frappe
import frappe.defaults
from frappe.query_builder import DocType
from frappe.query_builder.functions import Lower
from frappe.utils import cstr, get_fullname
from frappe.utils.nestedset import get_root_of
from pypika import Order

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
	customer, _contact = create_party(email, get_fullname(user) or email, portal_user=user)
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
	# ERPNext tells the session when a customer already has this name. A shopper must not learn that.
	with muted_messages():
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


@contextmanager
def muted_messages():
	muted = frappe.flags.mute_messages
	frappe.flags.mute_messages = True
	try:
		yield
	finally:
		frappe.flags.mute_messages = muted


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


def is_unclaimed_party(customer_name: str, contact_name: str | None) -> bool:
	"""No account has taken over this customer or contact, so they still belong to the guest who made them."""
	return not frappe.db.exists("Portal User", {"parent": customer_name, "parenttype": "Customer"}) and not (
		contact_name and frappe.db.get_value("Contact", contact_name, "user")
	)


def close_email_enrolment(customer, method=None):
	"""Once staff remove a portal user, only staff add portal users to this customer."""
	previous = customer.get_doc_before_save()
	if not previous:
		return
	users = {row.user for row in customer.portal_users}
	if any(row.user not in users for row in previous.portal_users):
		customer.commera_staff_manage_portal_users = 1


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
	email = get_user_email(user)
	links = get_parties_of_email(email)
	memberships = frappe.get_all(
		"Portal User", filters={"user": user}, fields=["parenttype", "parent"], order_by="creation desc"
	)
	joined = {(row.parenttype, row.parent) for row in memberships}
	parties = [(link.link_doctype, link.link_name) for link in links]
	parties = [party for party in parties if party in joined]
	parties += [(row.parenttype, row.parent) for row in memberships if row.parenttype == "Customer"]
	for doctype, name in parties:
		if frappe.db.exists(doctype, name):
			return [doctype, name, False]

	# The oldest contact first: anyone can add a newer one by typing this email at guest checkout.
	for link in sorted(links, key=lambda link: link.creation):
		if (
			link.link_doctype == "Customer"
			and link.user in (None, "", user)
			and can_join_by_email(link.link_name, email, user)
		):
			return ["Customer", link.link_name, True]
	return []


def get_parties_of_email(email: str) -> list:
	"""The Customers and Suppliers of every Contact with this email, the newest contact first."""
	link, contact, contact_email = DocType("Dynamic Link"), DocType("Contact"), DocType("Contact Email")
	return (
		frappe.qb.from_(contact_email)
		.join(contact)
		.on((contact.name == contact_email.parent) & (contact_email.parenttype == "Contact"))
		.join(link)
		.on((link.parent == contact.name) & (link.parenttype == "Contact"))
		.select(link.link_doctype, link.link_name, contact.user, contact.creation)
		.where((contact_email.email_id == email) & link.link_doctype.isin(["Customer", "Supplier"]))
		.orderby(contact.creation, order=Order.desc)
		.orderby(contact.name, link.idx)
		.run(as_dict=True)
	)


def can_join_by_email(customer_name: str, email: str, user: str) -> bool:
	"""Only a person's own customer, which no account uses yet. Staff add everyone else as a portal user."""
	customer = frappe.db.get_value(
		"Customer",
		customer_name,
		["customer_type", "commera_b2b_status", "commera_staff_manage_portal_users"],
		as_dict=True,
	)
	return bool(
		customer
		and customer.customer_type == "Individual"
		and not customer.commera_b2b_status
		and not customer.commera_staff_manage_portal_users
		and not frappe.db.exists("Portal User", {"parent": customer_name, "parenttype": "Customer"})
		and not has_contact_of_another_person(customer_name, email, user)
	)


def has_contact_of_another_person(customer_name: str, email: str, user: str) -> bool:
	link, contact, contact_email = DocType("Dynamic Link"), DocType("Contact"), DocType("Contact Email")
	rows = (
		frappe.qb.from_(link)
		.join(contact)
		.on(contact.name == link.parent)
		.left_join(contact_email)
		.on((contact_email.parent == contact.name) & (contact_email.parenttype == "Contact"))
		.select(contact.name, contact.user, Lower(contact_email.email_id))
		.where(
			(link.parenttype == "Contact")
			& (link.link_doctype == "Customer")
			& (link.link_name == customer_name)
		)
		.run()
	)
	if any(contact_user not in (None, "", user) for _name, contact_user, _address in rows):
		return True
	own_contacts = {name for name, _contact_user, address in rows if address == email.lower()}
	return any(address and name not in own_contacts for name, _contact_user, address in rows)
