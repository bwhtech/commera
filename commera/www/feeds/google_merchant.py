import frappe

from commera.discovery.merchant_feed import FEED_RETRY_AFTER_SECONDS, FeedBusy, MerchantFeed
from commera.storefront.access import is_storefront_hidden


def get_context(context):
	context.no_cache = 1
	if is_storefront_hidden():
		raise frappe.DoesNotExistError
	try:
		context.content = MerchantFeed().get_xml()
	except FeedBusy:
		frappe.local.response_headers["Retry-After"] = str(FEED_RETRY_AFTER_SECONDS)
		raise
