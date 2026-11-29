from commera.merchant_feed import MerchantFeed


def get_context(context):
	context.no_cache = 1
	context.content = MerchantFeed().get_xml()
