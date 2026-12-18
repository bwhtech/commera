from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import (
	clear_settings_cache,
	seed_default_routes,
)


def execute():
	clear_settings_cache()
	seed_default_routes()
