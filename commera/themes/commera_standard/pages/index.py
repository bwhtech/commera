from commera.shop_themes.listing import LISTING_SSR_QUERY_PARAMS, populate_listing_context
from commera.shop_themes.sections import shows_section
from commera.www.index import set_home_seo

cacheable_ssr = True
ssr_query_params = LISTING_SSR_QUERY_PARAMS


def get_context(context):
	if shows_section("index", "product_list"):
		populate_listing_context(context, base_path="/", allow_search=False, allow_collection=False)
	set_home_seo(context)
	return context
