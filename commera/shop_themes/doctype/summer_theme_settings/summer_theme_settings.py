# Copyright (c) 2026, hussain@buildwithhussain.com and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class SummerThemeSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF
		from frappe.website.doctype.website_slideshow_item.website_slideshow_item import WebsiteSlideshowItem

		from commera.commera_ecommerce.doctype.recommended_variant.recommended_variant import (
			RecommendedVariant,
		)
		from commera.shop_themes.doctype.summer_hero_slide.summer_hero_slide import SummerHeroSlide
		from commera.shop_themes.doctype.summer_promo_banner.summer_promo_banner import SummerPromoBanner

		best_picks: DF.Table[RecommendedVariant]
		collection_banners: DF.Table[SummerPromoBanner]
		deal_picks: DF.Table[RecommendedVariant]
		featured_picks: DF.Table[RecommendedVariant]
		hero_slides: DF.Table[SummerHeroSlide]
		offer_banners: DF.Table[SummerPromoBanner]
		shop_by_category: DF.Table[WebsiteSlideshowItem]
	# end: auto-generated types

	_DOCTYPE_NAME = "Summer Theme Settings"
