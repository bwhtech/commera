import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.rate_limiter import rate_limit
from frappe.utils.data import cint, cstr

from commera.catalog.reviews import PAGE_LENGTH
from commera.catalog.reviews import get_reviews as _get_reviews
from commera.orders.access import get_shopper_order_condition
from commera.orders.queries import is_webshop_order

MAX_COMMENT_LENGTH = 2000
MAX_REVIEW_TITLE_LENGTH = 140


def find_qualifying_purchase(variant: str) -> dict | None:
	"""Keyed on the shopper's orders, never Customer — customers/party.py mints a new Customer whenever the
	Contact/Portal-User lookup misses, so a customer-keyed query under-reports."""
	sales_order = frappe.qb.DocType("Sales Order")
	sales_order_item = frappe.qb.DocType("Sales Order Item")
	color_size_item = frappe.qb.DocType("Color Size Item")

	rows = (
		frappe.qb.from_(sales_order)
		.join(sales_order_item)
		.on(sales_order_item.parent == sales_order.name)
		.join(color_size_item)
		.on(color_size_item.item_code == sales_order_item.item_code)
		.select(sales_order.name.as_("sales_order"), sales_order_item.item_code.as_("item_code"))
		.where(get_shopper_order_condition(frappe.session.user))
		.where(is_webshop_order(sales_order))
		.where(color_size_item.parenttype == "Style Attribute Variant")
		.where(color_size_item.parent == variant)
		.orderby(sales_order.creation, order=Order.desc)
		.limit(1)
	).run(as_dict=True)

	return rows[0] if rows else None


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60 * 60)
def submit_review(variant: str, rating: int, review_title: str | None = None, comment: str | None = None):
	"""Not buyer-gated on purpose — the Verified Purchase badge distinguishes a reviewer who actually
	ordered. Always lands unpublished."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Sign in to write a review"), frappe.PermissionError)

	if not frappe.db.exists("Style Attribute Variant", {"name": variant, "is_published": 1}):
		frappe.throw(_("Product not found"), frappe.DoesNotExistError)

	rating = cint(rating)
	if not 1 <= rating <= 5:
		frappe.throw(_("Rating must be between 1 and 5"))

	review_title = cstr(review_title).strip()[:MAX_REVIEW_TITLE_LENGTH]
	comment = cstr(comment).strip()
	if len(comment) > MAX_COMMENT_LENGTH:
		frappe.throw(
			_("Review must be {0} characters or fewer (currently {1}).").format(
				MAX_COMMENT_LENGTH, len(comment)
			)
		)

	if frappe.db.exists("Product Review", {"variant": variant, "owner": frappe.session.user}):
		frappe.throw(_("You have already reviewed this product"))

	purchase = find_qualifying_purchase(variant)
	item_style = frappe.db.get_value("Style Attribute Variant", variant, "item_style")

	review = frappe.new_doc("Product Review")
	review.variant = variant
	review.item_style = item_style
	review.rating = rating
	review.review_title = review_title
	review.comment = comment
	review.verified_purchase = 1 if purchase else 0
	review.sales_order = purchase.sales_order if purchase else None
	review.purchased_item = purchase.item_code if purchase else None
	review.is_published = 0
	savepoint = "create_product_review"
	frappe.db.savepoint(savepoint)
	try:
		# Portal shoppers have no create permission on Product Review; the checks above are the gate.
		review.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		frappe.db.rollback(save_point=savepoint)
		# The upfront exists() check is TOCTOU under concurrent submits; the primary-key collision
		# is the real guard, this just keeps the loser's error message friendly.
		frappe.throw(_("You have already reviewed this product"))
	else:
		frappe.db.release_savepoint(savepoint)

	return review.name


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60 * 60)
def update_review(name: str, rating: int, review_title: str | None = None, comment: str | None = None):
	"""Every edit goes back through moderation: an approved review that could be silently rewritten
	would put unvetted text straight on the storefront."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Sign in to edit your review"), frappe.PermissionError)

	if frappe.db.get_value("Product Review", name, "owner") != frappe.session.user:
		frappe.throw(_("Review not found"), frappe.DoesNotExistError)

	rating = cint(rating)
	if not 1 <= rating <= 5:
		frappe.throw(_("Rating must be between 1 and 5"))

	review_title = cstr(review_title).strip()[:MAX_REVIEW_TITLE_LENGTH]
	comment = cstr(comment).strip()
	if len(comment) > MAX_COMMENT_LENGTH:
		frappe.throw(
			_("Review must be {0} characters or fewer (currently {1}).").format(
				MAX_COMMENT_LENGTH, len(comment)
			)
		)

	review = frappe.get_doc("Product Review", name)
	review.rating = rating
	review.review_title = review_title
	review.comment = comment
	# verified_purchase/sales_order/purchased_item stay frozen at submission time, so a later
	# cancellation or return cannot strip a badge the merchant already vetted.
	review.is_published = 0
	# Portal shoppers have no write permission on Product Review; the owner check above is the gate.
	review.save(ignore_permissions=True)

	return get_reviews(review.variant)


# Guest read is deliberate: a product page must show its reviews to signed-out shoppers, and only
# is_published rows and their aggregates ever leave here.
@frappe.whitelist(  # nosemgrep: security.guest-whitelisted-method
	allow_guest=True, methods=["GET", "POST"], rate_limit=None
)
def get_reviews(variant: str, start: int = 0, page_length: int = PAGE_LENGTH):
	"""Published reviews for the storefront, plus the summary, histogram and the session's own
	review/write state."""
	return _get_reviews(variant, start=start, page_length=page_length)
