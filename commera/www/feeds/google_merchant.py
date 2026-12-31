import frappe

from commera.discovery.merchant_feed import MerchantFeed
from commera.storefront.access import is_storefront_hidden


def get_context(context):
	context.no_cache = 1
	if is_storefront_hidden():
		raise frappe.DoesNotExistError
	context.content = MerchantFeed().get_xml()
