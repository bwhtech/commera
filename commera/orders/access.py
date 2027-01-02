import hmac
from urllib.parse import urlencode, urljoin, urlsplit

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.query_builder.functions import Lower
from frappe.utils import add_days, cint, cstr, get_datetime, get_url, now_datetime

from commera.checkout.guest import retire_guest_cart_key
from commera.localization import StorefrontLanguages

OWNER_ACCESS = "owner"
FULL_ACCESS = "full"
LIMITED_ACCESS = "limited"

ORDER_ACCESS_FIELDS = (
	"name",
	"owner",
	"creation",
	"custom_order_access_key",
	"custom_order_access_key_issued_on",
)


def set_order_access_key(sales_order) -> str:
	# Idempotent: the confirmation email can issue the key before checkout does, and both must share one link.
	return sales_order.get("custom_order_access_key") or reset_order_access_key(sales_order)


def reset_order_access_key(sales_order) -> str:
	key = frappe.generate_hash(length=32)
	sales_order.db_set(
		{"custom_order_access_key": key, "custom_order_access_key_issued_on": now_datetime()},
		update_modified=False,
	)
	return key


def _normalize_authority(authority: str, scheme: str) -> tuple[str, int | None] | None:
	try:
		parsed = urlsplit(f"//{authority}")
		port = parsed.port
	except ValueError:
		return None
	if parsed.netloc != authority or not parsed.hostname or parsed.username is not None:
		return None
	default_port = {"http": 80, "https": 443}.get(scheme)
	return parsed.hostname.removesuffix("."), None if port == default_port else port


def get_order_email_origin() -> str:
	if frappe.conf.host_name or frappe.conf.hostname:
		return get_url(allow_header_override=False)

	request = getattr(frappe.local, "request", None)
	secure = request and (request.is_secure or frappe.get_request_header("X-Forwarded-Proto") == "https")
	request_scheme = "https" if secure else "http"
	request_authority = _normalize_authority(request.host, request_scheme) if request else None
	canonical_origin = None
	matches = []
	for entry in frappe.conf.domains or ():
		domain = entry if isinstance(entry, str) else entry.get("domain")
		if not domain:
			continue
		has_scheme = "://" in domain
		origin = urlsplit(domain if has_scheme else f"https://{domain}")
		authority = origin.netloc
		canonical_origin = canonical_origin or f"{origin.scheme}://{authority}"
		scheme = origin.scheme if has_scheme else request_scheme
		if request_authority is not None and request_authority == _normalize_authority(authority, scheme):
			matches.append(f"{scheme}://{authority}")

	# Default ports normalize away, so http://host:80 also matches an HTTPS request on :443.
	if matches:
		return next((match for match in matches if match.startswith(f"{request_scheme}://")), matches[0])
	if canonical_origin:
		return canonical_origin
	if request and request.host.lower() == (frappe.local.site or "").lower():
		return f"{request_scheme}://{request.host}"
	return get_url(allow_header_override=False)


def get_order_link(sales_order, *, from_request: bool = False) -> str | None:
	key = sales_order.get("custom_order_access_key")
	if not key:
		return None
	languages = StorefrontLanguages.load()
	language = languages.find(frappe.local.lang) or languages.default
	query = urlencode({"order_id": sales_order.name, "key": key})
	path = f"/{language.code.lower()}/account/orders/detail?{query}"
	return get_url(path) if from_request else urljoin(get_order_email_origin(), path)


def get_order_access(order_name: str | int, key: str | None = None) -> str | None:
	order = frappe.db.get_value("Sales Order", order_name, ORDER_ACCESS_FIELDS, as_dict=True)
	if not order:
		return None
	if is_shoppers_order(order):
		return OWNER_ACCESS
	return get_key_access(order, key)


def validate_order_access(order_name: str | int, key: str | None = None) -> str:
	"""How much of the order this session may see. A key that no longer fits never counts as full access."""
	if access := get_order_access(order_name, key):
		return access
	validate_document_access("Sales Order", order_name)
	return FULL_ACCESS


def is_shoppers_order(order) -> bool:
	user = frappe.session.user
	if user == "Guest":
		return False
	if order.owner == user:
		return True
	sales_order = DocType("Sales Order")
	return bool(
		frappe.qb.from_(sales_order)
		.select(sales_order.name)
		.where((sales_order.name == order.name) & get_shopper_order_condition(user))
		.run()
	)


def get_shopper_order_condition(user: str):
	"""Orders the user placed, and guest-cart orders placed with their email: signing in proved they own it."""
	sales_order = DocType("Sales Order")
	if user == "Guest":
		# Match nothing: `owner == "Guest"` would hand a guest every order a guest session owns.
		return sales_order.name.isnull()
	email = cstr(frappe.db.get_value("User", user, "email"))
	return (sales_order.owner == user) | get_guest_order_condition(email)


def get_guest_order_condition(email: str):
	sales_order = DocType("Sales Order")
	order_line, cart = DocType("Sales Order Item"), DocType("Quotation")
	guest_orders = (
		frappe.qb.from_(order_line)
		.join(cart)
		.on(cart.name == order_line.prevdoc_docname)
		.select(order_line.parent)
		.where((order_line.parenttype == "Sales Order") & (cart.custom_guest_cart_key != ""))
	)
	# Checkout lowercases contact_email, but User.email keeps the case the shopper signed up with.
	return (Lower(sales_order.contact_email) == email.lower()) & sales_order.name.isin(guest_orders)


def has_guest_order(email: str) -> bool:
	sales_order = DocType("Sales Order")
	return bool(
		frappe.qb.from_(sales_order)
		.select(sales_order.name)
		.where(get_guest_order_condition(email))
		.limit(1)
		.run()
	)


def get_key_access(order, key: str | None) -> str | None:
	stored_key = order.get("custom_order_access_key")
	if not key or not stored_key:
		return None
	if not hmac.compare_digest(cstr(key).encode(), stored_key.encode()):
		return None
	return FULL_ACCESS if is_within_link_window(order) else LIMITED_ACCESS


def is_within_link_window(order) -> bool:
	link_days = cint(frappe.get_cached_value("Commera Settings", "Commera Settings", "guest_order_link_days"))
	if not link_days:
		return True
	issued_on = order.get("custom_order_access_key_issued_on") or order.get("creation")
	return now_datetime() <= add_days(get_datetime(issued_on), link_days)


def email_order_link(order_number: str, email: str) -> str:
	order_number = cstr(order_number).strip()
	email = cstr(email).strip().lower()
	if order_number and email:
		contact_email = frappe.db.get_value("Sales Order", order_number, "contact_email")
		if contact_email and contact_email.strip().lower() == email:
			send_order_link_email(order_number, contact_email)
	return _("If that order number and email match an order, we have emailed you a link to it.")


def send_order_link_email(order_name: str, recipient: str):
	from commera.emails.notifications import send_order_email

	sales_order = frappe.get_doc("Sales Order", order_name)
	# A fresh key restarts the full-detail window and retires any older link that may have been shared.
	reset_order_access_key(sales_order)
	retire_guest_cart_key([item.prevdoc_docname for item in sales_order.items if item.prevdoc_docname])
	send_order_email("order_link", sales_order, [recipient])


def validate_document_access(doctype: str, name: str | int, key: str | None = None):
	"""Return the document only if the session owns it, holds read permission on it, or holds its order key."""
	# Sales Order names are sequential, so every refusal must read the same: a "not found" or a
	# permission log would let a guest probing order numbers tell real orders from missing ones.
	if not frappe.db.exists(doctype, name):
		raise frappe.PermissionError
	document = frappe.get_doc(doctype, name)
	# Every signed-out visitor is the same "Guest" user, so a guest owner identifies nobody.
	if document.owner == frappe.session.user != "Guest":
		return document
	if doctype == "Sales Order" and (is_shoppers_order(document) or get_key_access(document, key)):
		return document
	if frappe.has_permission(doctype, "read", document):
		return document
	# has_permission logs its refusal even with throw off, and that log alone marks the order as real.
	frappe.clear_messages()
	raise frappe.PermissionError
