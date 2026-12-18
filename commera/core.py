import hashlib
import json
import os
import pickle
import random
import time
from contextlib import contextmanager
from functools import wraps

import frappe
import frappe.defaults
from frappe import _
from frappe.contacts.doctype.address.address import get_address_display
from frappe.contacts.doctype.contact.contact import get_contact_name
from frappe.query_builder import DocType
from frappe.utils import cstr, flt, get_fullname
from frappe.utils.nestedset import get_root_of

from commera.guest import get_guest_cart_name, is_guest, validate_guest_checkout_enabled
from commera.plugin_events import get_plugin_fieldnames

COD_PAYMENT_MODE = "COD"
OTP_EXPIRY_SECONDS = 5 * 60
DEADLOCK_ATTEMPTS = 3
ADDRESS_TYPES = ("Billing", "Shipping")
CHECKOUT_ADDRESS_TITLE_PREFIX = "Shop {} Address - "


def is_cod(payment_mode: str | None) -> bool:
	return (payment_mode or "").strip().casefold() == COD_PAYMENT_MODE.casefold()


@contextmanager
def system_user_session(user: str = "Administrator"):
	"""Place the accounting documents as `user`, then hand the session back.

	ERPNext's get_party_account checks frappe.has_permission directly, so no ignore_permissions reaches it.
	"""
	# frappe.set_user() mutates frappe.local.session in place, stamping "sid" with the username and wiping
	# local.session.data, so restore the snapshot verbatim rather than calling it again for the shopper.
	live_session_snapshot = frappe.local.session.copy()
	# set_user() also empties form_dict, which holds the request's `_lang`.
	form_dict = frappe.local.form_dict
	try:
		# Audited: the docstring above and the snapshot restore below are why this is safe.
		frappe.set_user(user)  # nosemgrep: security.frappe-setuser
		yield
	finally:
		frappe.local.session.update(live_session_snapshot)
		frappe.local.form_dict = form_dict
		frappe.local.cache = {}
		frappe.local.role_permissions = {}
		frappe.local.user_perms = None


@contextmanager
def latest_committed_reads():
	# MariaDB 11.6+ turns innodb_snapshot_isolation on: a locking read or update of a row another request
	# committed after this transaction began fails with 1020 instead of returning the latest version.
	setting = (
		frappe.db.sql("SHOW SESSION VARIABLES LIKE 'innodb_snapshot_isolation'")
		if frappe.db.db_type == "mariadb"
		else ()
	)
	if not setting or setting[0][1] != "ON":
		yield
		return
	frappe.db.sql("SET SESSION innodb_snapshot_isolation = OFF")
	try:
		yield
	finally:
		frappe.db.sql("SET SESSION innodb_snapshot_isolation = ON")


# Rolls back the whole transaction, so wrap a request's entire unit of work, never a step inside one.
def retry_on_deadlock(function):
	@wraps(function)
	def wrapper(*args, **kwargs):
		for attempt in range(1, DEADLOCK_ATTEMPTS + 1):
			try:
				return function(*args, **kwargs)
			except frappe.QueryDeadlockError:
				if attempt == DEADLOCK_ATTEMPTS:
					raise
				frappe.db.rollback()
				time.sleep(random.uniform(0.05, 0.2) * attempt)

	return wrapper


def stock_receipt_payload(received_quantities, valuation_rates):
	return [
		{code: flt(value) for code, value in values.items()} if isinstance(values, dict) else values
		for values in (frappe.parse_json(received_quantities), frappe.parse_json(valuation_rates or {}))
	]


def run_once_per_request_key(scope: str, request_key: str | None, payload, action):
	"""Commit the booking and its replay result in the same transaction."""
	if not request_key:
		return action()
	name = hashlib.sha256(json.dumps([frappe.session.user, scope, request_key]).encode()).hexdigest()
	fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
	doctype = "Commera Booking Request"
	with latest_committed_reads():
		claim = frappe.qb.DocType(doctype)
		insert = frappe.qb.into(claim).columns(claim.name, claim.fingerprint).insert(name, fingerprint)
		if frappe.db.db_type == "mariadb":
			insert = insert.on_duplicate_key_update(claim.name, claim.name)
		else:
			insert = insert.on_conflict(claim.name).do_nothing()
		insert.run()
		stored = frappe.db.get_value(doctype, name, ["fingerprint", "result"], as_dict=True, for_update=True)
	if stored.fingerprint != fingerprint:
		frappe.throw(_("This request key was already used with different booking details."))
	if stored.result is not None:
		return frappe.parse_json(stored.result)

	result = action()
	frappe.db.set_value(doctype, name, "result", json.dumps(result))
	return result


def generate_otp():
	"""Generates a cryptographically secure random OTP"""

	return int.from_bytes(os.urandom(5), byteorder="big") % 900000 + 100000


def get_otp_key(email: str, purpose: str | None = None) -> str:
	return f"otp:{purpose}:{email}" if purpose else f"otp:{email}"


def get_otp_attempts_key(email: str, purpose: str | None = None) -> str:
	return f"otp_attempts:{purpose}:{email}" if purpose else f"otp_attempts:{email}"


def send_otp(
	email, purpose: str | None = None, *, send_in_developer_mode: bool = False, origin: str | None = None
):
	"""Generate OTP and store it temporarily in Redis"""

	otp = generate_otp()
	cache_key = frappe.cache.make_key(get_otp_key(email, purpose))
	attempts_key = frappe.cache.make_key(get_otp_attempts_key(email, purpose))
	with frappe.cache.pipeline() as transaction:
		transaction.set(cache_key, pickle.dumps(otp, protocol=pickle.HIGHEST_PROTOCOL), ex=OTP_EXPIRY_SECONDS)
		transaction.delete(attempts_key)
		transaction.execute()
	frappe.local.cache.pop(cache_key, None)

	if frappe.conf.developer_mode and not send_in_developer_mode:
		print(f"OTP for {email}: {otp}")
		return

	from commera.notifications import get_brand_context, send_customer_email

	brand = get_brand_context(origin=origin)
	send_customer_email(
		"sign_in_code",
		[email],
		{
			"brand": brand,
			"store_name": brand["name"],
			"code": otp,
			"expires_in_minutes": OTP_EXPIRY_SECONDS // 60,
		},
		now=True,
	)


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
	from commera.storefront_cache import bump_party

	bump_party()


def get_cached_portal_customer(user: str | None) -> str | None:
	if not user:
		return None
	from commera.storefront_cache import get_epoch_cached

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
	from commera.storefront_cache import get_epoch_cached

	return get_epoch_cached(
		"user_party", user, ("party",), lambda: _resolve_existing_party_ref(user), ttl=300
	)


def get_party(user=None, create: bool = True):
	"""The shopper's Customer. Without `create`, None when they have none yet."""
	if not user:
		user = frappe.session.user

	if user == "Guest":
		raise frappe.PermissionError

	from commera.storefront_cache import bump_party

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


def get_open_cart_quotation_meta(fields: list[str] | None = None, party=None) -> frappe._dict | None:
	"""Canonical open shopping-cart Quotation lookup shared by checkout reads and writes."""
	fields = fields or ["name"]
	if is_guest():
		validate_guest_checkout_enabled()
		cart_name = get_guest_cart_name()
		if not cart_name:
			return None
		if fields == ["name"]:
			return frappe._dict(name=cart_name)
		return frappe.db.get_value("Quotation", cart_name, fields, as_dict=True)

	if party is None:
		party = get_party(create=False)
	if not party:
		return None

	return frappe.db.get_value(
		"Quotation",
		{
			"party_name": party.name,
			"contact_email": get_user_email(),
			"order_type": "Shopping Cart",
			"docstatus": 0,
			# A guest who typed this shopper's email booked that cart to them, but it is not theirs to see.
			"custom_guest_cart_key": ("is", "not set"),
		},
		fields,
		order_by="modified desc",
		as_dict=True,
	)


def _get_cart_quotation(party=None):
	if is_guest():
		return get_guest_cart_quotation()

	if not party:
		party = get_party()

	if meta := get_open_cart_quotation_meta(["name"], party=party):
		return frappe.get_cached_doc("Quotation", meta.name)
	return new_cart_quotation(party, get_user_email())


def get_guest_cart_quotation():
	validate_guest_checkout_enabled()
	cart_name = get_guest_cart_name()
	if not cart_name:
		raise frappe.PermissionError
	return frappe.get_cached_doc("Quotation", cart_name)


def new_cart_quotation(party, email: str, contact_person: str | None = None):
	commera_settings = frappe.get_cached_doc("Commera Settings")
	company = commera_settings.get("company") or frappe.get_cached_value(
		"Global Defaults", "Global Defaults", "default_company"
	)
	quotation_doc = frappe.new_doc("Quotation")
	quotation_doc.quotation_to = party.doctype
	quotation_doc.company = company
	quotation_doc.order_type = "Shopping Cart"
	quotation_doc.party_name = party.name
	quotation_doc.contact_person = contact_person or frappe.db.get_value("Contact", {"email_id": email})
	quotation_doc.contact_email = email
	quotation_doc.flags.ignore_permissions = True
	from commera.taxes.regional import india

	with india.gst_template_access():
		quotation_doc.run_method("set_missing_values")
	if india.is_installed():
		india.use_address_without_gstin(quotation_doc)
	if sale_price_list := frappe.get_cached_value("Commera Settings", "Commera Settings", "sale_price_list"):
		quotation_doc.selling_price_list = sale_price_list
	return quotation_doc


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
	"""Website users may add or change links only to their own party."""
	user = frappe.session.user
	if (
		doc.flags.ignore_permissions
		or user == "Guest"
		or frappe.get_cached_value("User", user, "user_type") != "Website User"
	):
		return
	party = get_party(user, create=False)
	own_link = (party.doctype, party.name) if party else None
	previous = doc.get_doc_before_save()
	existing_links = (
		{(link.name, link.link_doctype, link.link_name) for link in previous.links} if previous else set()
	)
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
