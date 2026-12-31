"""Storefront product review queries, rating summaries, and histograms."""

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Avg, Count
from frappe.utils.data import cint, flt

from commera.storefront.access import get_store_name

PAGE_LENGTH = 10
MAX_PAGE_LENGTH = 50


def get_rating_summary(variant: str) -> dict:
	"""Published-only average + count for one variant, in a single query."""
	product_review = frappe.qb.DocType("Product Review")
	rows = (
		frappe.qb.from_(product_review)
		.select(
			Count(product_review.name).as_("review_count"), Avg(product_review.rating).as_("average_rating")
		)
		.where(product_review.variant == variant)
		.where(product_review.is_published == 1)
	).run(as_dict=True)

	row = rows[0] if rows else None
	return {
		"review_count": cint(row.review_count) if row else 0,
		"average_rating": flt(row.average_rating) if row and row.average_rating else 0.0,
	}


def get_rating_histogram(variant: str) -> dict:
	"""Published-only 1-5 star counts for one variant, in a single query."""
	product_review = frappe.qb.DocType("Product Review")
	rows = (
		frappe.qb.from_(product_review)
		.select(product_review.rating, Count(product_review.name).as_("count"))
		.where(product_review.variant == variant)
		.where(product_review.is_published == 1)
		.groupby(product_review.rating)
	).run(as_dict=True)

	count_by_rating = {cint(row.rating): cint(row["count"]) for row in rows}
	return {rating: count_by_rating.get(rating, 0) for rating in range(1, 6)}


def get_own_review(variant: str) -> dict | None:
	"""What the session's own review currently says, so the storefront can pre-fill its edit form."""
	row = frappe.db.get_value(
		"Product Review",
		{"variant": variant, "owner": frappe.session.user},
		["name", "rating", "review_title", "comment", "is_published"],
		as_dict=True,
	)
	if not row:
		return None

	return {
		"name": row.name,
		"rating": cint(row.rating),
		"review_title": row.review_title,
		"comment": row.comment,
		"is_published": bool(cint(row.is_published)),
	}


def get_reviews(variant: str, start: int = 0, page_length: int = PAGE_LENGTH) -> dict:
	"""Published reviews for the storefront, plus the summary, histogram and the session's own
	review/write state. One query per concern; reviewer names are batched, never fetched per row."""
	# A negative LIMIT or OFFSET is a SQL error, so clamp both.
	start_int = max(0, cint(start))
	limit_int = min(max(1, cint(page_length) or PAGE_LENGTH), MAX_PAGE_LENGTH)

	def _build():
		if not frappe.db.exists("Style Attribute Variant", variant):
			frappe.throw(_("Product not found"))

		histogram = get_rating_histogram(variant)
		total = sum(histogram.values())
		average_rating = (
			flt(sum(rating * count for rating, count in histogram.items()) / total) if total else 0.0
		)

		review_rows = _fetch_published_review_rows(variant, limit_int, start_int) if total else []
		# Guests read this, so a reply names the store and an unnamed reviewer stays anonymous.
		store_name = get_store_name()
		reviews = [
			{
				"name": row.name,
				"reviewer": row.reviewer_name or _("Customer"),
				"rating": cint(row.rating),
				"review_title": row.review_title,
				"comment": row.comment,
				"verified_purchase": bool(cint(row.verified_purchase)),
				"seller_reply": row.seller_reply,
				"replied_on": row.replied_on,
				"replied_by": (store_name or _("Store")) if row.seller_reply else None,
				"creation": row.creation,
			}
			for row in review_rows
		]

		signed_in = frappe.session.user != "Guest"
		own_review = get_own_review(variant) if signed_in else None

		return {
			"reviews": reviews,
			"total": total,
			"average_rating": average_rating,
			"review_count": total,
			"histogram": histogram,
			"my_review": own_review,
			"has_reviewed": bool(own_review),
			"can_review": signed_in and not own_review,
		}

	if frappe.session.user == "Guest" and 0 <= start_int <= 200 and limit_int == PAGE_LENGTH:
		from commera.storefront.cache import cached_guest_api

		return cached_guest_api(
			"reviews.get_reviews",
			(variant, start_int, limit_int),
			("reviews", "catalog"),
			_build,
			endpoint="commera.api.storefront.reviews.get_reviews",
			ttl=180,
			include_locale=False,
		)

	return _build()


def _fetch_published_review_rows(variant: str, limit: int, offset: int) -> list:
	product_review = frappe.qb.DocType("Product Review")
	user = frappe.qb.DocType("User")
	return (
		frappe.qb.from_(product_review)
		.left_join(user)
		.on(user.name == product_review.owner)
		.select(
			product_review.name,
			product_review.rating,
			product_review.review_title,
			product_review.comment,
			product_review.verified_purchase,
			product_review.seller_reply,
			product_review.replied_on,
			product_review.creation,
			user.full_name.as_("reviewer_name"),
		)
		.where(product_review.variant == variant)
		.where(product_review.is_published == 1)
		.orderby(product_review.creation, order=Order.desc)
		.limit(limit)
		.offset(offset)
	).run(as_dict=True)
