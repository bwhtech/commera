from commera.automation.events import AUTOMATION_EVENTS
from commera.sdk.events import build_commera_events_hook

app_name = "commera"
app_title = "Commera"
app_publisher = "hussain@buildwithhussain.com"
app_description = "Ecommerce extension for ERPNext"
app_email = "rahul@buildwithhussain.com"
app_license = "agpl-3.0"

# frappe/payments deliberately absent: Commera ships its own Payment Gateway Profile on bwh_payments_core.
required_apps = ["frappe/erpnext", "frappe/builder"]


# Only language-independent rules: commera.localization.routing redirects /<default>/* and /account.
website_redirects = [
	{"source": "/en-US/(.*)", "target": r"/en/\1"},
	{"source": "/en-GB/(.*)", "target": r"/en/\1"},
]

# localize_request strips the language prefix and redirects before any path resolver runs. No
# website_path_resolver here: Frappe keeps only the last app's, so ours would replace Builder's.
before_request = [
	"commera.checkout.item_price_guard.install_guard",
	"commera.localization.routing.localize_request",
]
after_request = [
	"commera.search.engine_cache.close_search_engine",
	"commera.discovery.markdown_pages.negotiation.add_alternate_link",
]
before_job = ["commera.checkout.item_price_guard.install_guard"]
# Frappe runs auth_hooks after its API key and OAuth checks, so a storefront API call knows its user.
auth_hooks = [
	"commera.storefront.access.block_private_storefront_api",
	"commera.localization.routing.localize_api_request",
]

website_route_rules = [
	{"from_route": "/commera/join", "to_route": "/commera-join"},
	# SPA client-side routing: every /commera deep link resolves to the same shell so a reload does not 404.
	{"from_route": "/commera/<path:app_path>", "to_route": "/commera"},
	# -> Products
	{"from_route": "/products", "to_route": "/products/list.html"},
	{"from_route": "/products/<path:route>", "to_route": "/products/details.html"},
	# -> Cart / Checkout
	{"from_route": "/cart", "to_route": "/cart/cart.html"},
	{"from_route": "/cart/checkout", "to_route": "/cart/checkout.html"},
	{"from_route": "/cart/recover", "to_route": "/cart/recover"},
	{"from_route": "/cart/<path:codes>", "to_route": "/cart/permalink.html"},
	# -> Account
	{"from_route": "/account/dashboard", "to_route": "/account/dashboard.html"},
	{"from_route": "/account/profile", "to_route": "/account/profile.html"},
	{"from_route": "/account/orders", "to_route": "/account/orders/index.html"},
	{"from_route": "/account/orders/confirmation", "to_route": "/account/orders/confirmation.html"},
	{"from_route": "/account/orders/detail", "to_route": "/account/orders/detail.html"},
	{"from_route": "/account/wishlist", "to_route": "/account/wishlist.html"},
	{"from_route": "/account/address", "to_route": "/account/address.html"},
	{"from_route": "/account/gift-cards", "to_route": "/account/gift-cards"},
	# -> Gift cards (balance route must stay before <token>)
	{"from_route": "/gift-cards/balance", "to_route": "/gift-cards/balance"},
	{"from_route": "/gift-cards/<token>", "to_route": "/gift-cards/view"},
	# ------------
	# Crawl infrastructure (language-agnostic)
	# ------------
	{"from_route": "/sitemap-<seg_type>-<page>.xml", "to_route": "sitemap_segment.xml"},
	{"from_route": "/og-image/<path:route>", "to_route": "/og_image_render"},
]

on_session_creation = "commera.commera.doctype.commera_cart.commera_cart.keep_guest_cart"
on_login = "commera.platform.roles.save_commera_default_app"

user_invitation = {
	"allowed_roles": {
		"System Manager": ["Commera Admin"],
		"Commera Admin": ["Commera Admin"],
	},
}

# Runs before every core renderer (frappe/website/path_resolver.py); the private-store gate must stay first.
page_renderer = [
	"commera.storefront.access.PrivateStorefrontPage",
	"commera.discovery.markdown_pages.renderer.MarkdownPageRenderer",
	"commera.builder_themes.renderer.BuilderThemePageRenderer",
	"commera.shop_themes.theme_resolver.ThemePageRenderer",
]

# Frappe Builder hooks (read only when Builder is installed): data and agent instructions for theme pages.
builder_page_data = ["commera.builder_themes.page_data.get_page_data"]
builder_agent_context = ["commera.builder_themes.agent_context.get_agent_context"]
builder_agent_tools = ["commera.builder_themes.agent_tools.get_tools"]
# The theme bar in the Builder editor. `bench build` builds it into public/builder_plugins/builder_plugin.
builder_plugins = ["builder_plugin"]

# frappe.clear_cache() flushes redis but not frappe.local, where the theme engine memoises - hence these.
clear_cache = [
	"commera.shop_themes.doctype.shop_theme.shop_theme.clear_theme_cache",
	"commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings.clear_settings_cache",
	"commera.plugins.registry.clear_registry_cache",
	"commera.storefront.plugins.clear_storefront_plugin_cache",
	"commera.catalog.base_prices.clear_base_prices_cache",
	"commera.storefront.cache.clear_all_storefront_caches",
	"commera.search.sqlite_product_search.clear_sqlite_meta_cache",
]

# Without this, records of a custom doctype never import on migrate (frappe/model/sync.py).
importable_doctypes = ["Shop Theme"]

doctype_js = {
	"Item": ["public/js/extends/item.js", "public/js/extends/ecommerce_tab.js"],
	"Sales Order": "public/js/extends/sales_order.js",
	"Delivery Note": "public/js/extends/delivery_note.js",
	"Shipment": "public/js/extends/shipment.js",
	"Style Attribute Variant": "public/js/extends/seo_listing.js",
	"Commera Collection": "public/js/extends/seo_listing.js",
	"Commera Settings": [
		"public/js/extends/seo_listing.js",
		"public/js/extends/footer_manager.js",
	],
}

before_install = "commera.importers.webshop.switch_off_webshop"
after_install = ["commera.setup.migrate.after_install", "commera.cloud.link.queue_initial_link"]
extend_bootinfo = "commera.cloud.link.queue_link_on_boot"

after_migrate = "commera.setup.migrate.after_migrate"
before_uninstall = [
	"commera.setup.customizations.delete_customizations",
	"commera.platform.roles.remove_commera_permissions",
]
after_app_install = [
	"commera.storefront.plugins.sync_storefront_apps",
	"commera.shipping.providers.validate_providers",
	"commera.commera_payment_gateways.connectors.validate_connectors",
]
before_app_install = "commera.commera_payment_gateways.connectors.refuse_bwh_payments"
before_app_uninstall = "commera.shipping.providers.disable_app_profiles"

commera_hooks = {
	"shipping_providers": [
		"Offline Shipping Settings",
		"Shiprocket Shipping Settings",
		"AfterShip Shipping Settings",
	],
	# Record fields merchants translate into Content Translation. Other apps add their own here.
	"translatable_resources": [
		{
			"type": "product",
			"doctype": "Style Attribute Variant",
			"fields": ["display_name", "description", "meta_title", "meta_description"],
			"label": "Products",
		},
		{
			"type": "collection",
			"doctype": "Commera Collection",
			"fields": ["title", "meta_title", "meta_description"],
			"label": "Collections",
		},
		{
			"type": "page",
			"doctype": "Shop Web Page",
			"fields": ["title", "content", "meta_title", "meta_description"],
			"label": "Info pages",
		},
		{
			"type": "footer_section",
			"doctype": "Footer Section Config",
			"fields": ["section_title"],
			"label": "Footer sections",
		},
		# Keyed by the row name, so a translation follows its link through edits and reorders.
		{"type": "footer_link", "doctype": "Footer Link", "fields": ["link_label"], "label": "Footer links"},
		{"type": "menu", "doctype": "Commera Menu", "fields": ["title"], "label": "Menus"},
		# A Single: its translations name the doctype as the record.
		{
			"type": "shop",
			"doctype": "Commera Settings",
			"fields": ["store_name", "default_meta_description"],
			"label": "Shop",
		},
		# The un-themed homepage. An image or link translation swaps the file or target per language.
		# Hero banners are not translated: each language can have its own rows, tagged with it.
		{
			"type": "landing_page",
			"doctype": "Landing Page Settings",
			"fields": [
				*(f"gif_{number}" for number in range(1, 5)),
				*(f"gif_url_{number}" for number in range(1, 5)),
				"banner_1",
				"banner_url_1",
			],
			"label": "Landing page",
		},
		{
			"type": "theme_section",
			"adapter": "commera.shop_themes.section_translations.ThemeSectionResource",
			"label": "Theme",
		},
	],
	"payment_connectors": [
		"Razorpay Gateway Settings",
		"Stripe Gateway Settings",
		"Telr Gateway Settings",
		"Tabby Gateway Settings",
		"Mpesa Gateway Settings",
	],
}
setup_wizard_complete = [
	"commera.setup.onboarding.queue_setup_wizard_post_tasks",
	"commera.cloud.link.queue_initial_link",
	"commera.plugins.user.add_plugin_user",
]

# Commera Webhooks: the handler counts only while an enabled webhook subscribes to the event.
commera_events = build_commera_events_hook()

# Frappe automation_engine hooks (Automation Flow actions, events, and relationships).
automation_actions = [
	"commera.automation.actions.SendAbandonedCheckoutEmail",
	"commera.automation.actions.SendStoreEmail",
	"commera.automation.actions.SendStoreEmailTemplate",
	"commera.automation.actions.SendQuoteReminder",
	"commera.automation.actions.GenerateDiscountCode",
	"commera.automation.actions.IssueGiftCard",
	"commera.automation.actions.SetCustomerGroup",
]
automation_relationships = ["commera.automation.relationships.CommeraRelationshipProvider"]
automation_events = [AUTOMATION_EVENTS]


doc_events = {
	"*": {
		# Move translations only when the rename runs, after Frappe validates the target.
		"after_rename": "commera.localization.content.rename_translations",
	},
	"Studio App": {
		"validate": "commera.commera.doctype.commera_custom_plugin.commera_custom_plugin.validate_studio_change",
	},
	"Studio App File": {
		"validate": "commera.commera.doctype.commera_custom_plugin.commera_custom_plugin.validate_studio_change",
	},
	"Studio Component": {
		"validate": "commera.commera.doctype.commera_custom_plugin.commera_custom_plugin.validate_studio_change",
	},
	"Studio Page": {
		"validate": "commera.commera.doctype.commera_custom_plugin.commera_custom_plugin.validate_studio_change",
	},
	"Website Settings": {
		"validate": "commera.localization.redirect_rules.canonicalize_redirect_targets",
		"on_update": "commera.storefront.cache.bump_shop",
	},
	"Company": {
		"on_update": "commera.storefront.cache.bump_shop",
	},
	"System Settings": {
		"on_update": "commera.storefront.cache.bump_shop",
	},
	"Address": {
		"validate": "commera.customers.addresses.validate_address_links",
		"on_trash": "commera.events.redaction.on_address_trash",
	},
	"User": {
		"after_rename": "commera.events.redaction.on_user_after_rename",
		"on_trash": "commera.events.redaction.on_user_trash",
	},
	"Item Group": {
		"before_validate": "commera.catalog.category_tree.set_item_group_displayname",
		"on_update": [
			"commera.catalog.collection_products.on_item_group_update",
			"commera.events.catalog_events.on_item_group_change",
			"commera.discounts.preview.clear_item_tax_cache",
			"commera.storefront.cache.bump_catalog_and_shop",
		],
		"on_trash": [
			"commera.events.catalog_events.on_item_group_change",
			"commera.discounts.preview.clear_item_tax_cache",
			"commera.storefront.cache.bump_catalog_and_shop",
		],
		"after_rename": [
			"commera.search.source_sync.on_collection_rename",
			"commera.discounts.preview.clear_item_tax_cache",
			"commera.storefront.cache.bump_catalog_and_shop",
		],
	},
	"Shop Web Page": {
		"on_update": [
			"commera.events.catalog_events.on_shop_web_page_change",
			"commera.storefront.cache.bump_shop",
		],
		"on_trash": [
			"commera.events.catalog_events.on_shop_web_page_change",
			"commera.localization.content.delete_translations",
			"commera.storefront.cache.bump_shop",
		],
	},
	"Footer Section Config": {
		"on_update": [
			"commera.events.catalog_events.on_menu_change",
			"commera.localization.content.delete_removed_row_translations",
			"commera.storefront.cache.bump_shop",
		],
		"on_trash": [
			"commera.localization.content.delete_translations",
			"commera.storefront.cache.bump_shop",
		],
	},
	"Commera Settings": {
		"on_update": [
			"commera.events.catalog_events.on_menu_change",
			"commera.platform.store_config.clear_selling_currencies_cache",
			"commera.storefront.cache.bump_prices_and_shop",
		]
	},
	"Price List": {
		"validate": [
			"commera.commera.doctype.commera_settings.commera_settings.validate_store_price_list",
			"commera.localization.market_setup.validate_price_list",
		],
		"on_update": [
			"commera.platform.store_config.clear_selling_currencies_cache",
			"commera.storefront.cache.bump_prices_and_shop",
		],
		"on_trash": [
			"commera.platform.store_config.clear_selling_currencies_cache",
			"commera.storefront.cache.bump_prices_and_shop",
		],
		"after_rename": [
			"commera.search.price_sync.on_price_list_rename",
			"commera.storefront.cache.bump_prices",
		],
	},
	"Tax Rule": {
		"on_update": "commera.checkout.taxes.clear_tax_rules_cache",
		"on_trash": "commera.checkout.taxes.clear_tax_rules_cache",
	},
	"Pricing Rule": {
		"on_update": [
			"commera.discounts.preview.clear_pricing_rules_cache",
			"commera.storefront.cache.bump_prices",
		],
		"on_trash": [
			"commera.discounts.preview.clear_pricing_rules_cache",
			"commera.storefront.cache.bump_prices",
		],
	},
	"Account": {
		"on_update": "commera.gift_cards.accounting.cover_tax_account",
	},
	"Item Tax Template": {
		"on_update": "commera.discounts.preview.clear_item_tax_cache",
		"on_trash": "commera.discounts.preview.clear_item_tax_cache",
	},
	"Customer": {
		"on_update": "commera.customers.party.clear_user_party_cache",
		"on_trash": [
			"commera.customers.party.clear_user_party_cache",
			"commera.events.redaction.on_customer_trash",
		],
	},
	"Contact": {
		"on_update": "commera.customers.party.clear_user_party_cache",
		"on_trash": "commera.customers.party.clear_user_party_cache",
	},
	"Sales Taxes and Charges Template": {
		"validate": "commera.localization.market_setup.validate_tax_template",
		"on_update": "commera.storefront.cache.bump_prices_and_shop",
		"on_trash": "commera.storefront.cache.bump_prices_and_shop",
	},
	"Shipping Rule": {
		"validate": ["commera.localization.market_setup.validate_shipping_rule"],
		"on_update": "commera.storefront.cache.bump_shop",
		"on_trash": "commera.storefront.cache.bump_shop",
	},
	"Gateway Payment Request": {
		"on_update": "commera.checkout.payment_request.on_payment_request_update",
	},
	"Quotation": {
		"before_validate": [
			"commera.gift_cards.checkout.sync_gift_card_flags",
			"commera.discounts.pricing.remove_code_discounts",
		],
		"validate": [
			"commera.discounts.pricing.apply_code_discounts",
			"commera.checkout.paid_checkout.restore_accepted_addresses",
			"commera.taxes.business.validate_identity_fields",
			"commera.gift_cards.recipient.validate_doc_gift_card_recipients",
			"commera.gift_cards.redemption.allocate_gift_cards_on_quotation",
		],
		"on_late_payment": "commera.commera_payment_gateways.late_payments.notify_store_owners",
	},
	"Sales Order": {
		"on_refund_update": "commera.events.order_events.on_refund_update",
		"before_insert": "commera.discounts.pricing.drop_copied_discounts",
		"before_validate": [
			"commera.gift_cards.checkout.sync_gift_card_flags",
			"commera.discounts.pricing.remove_code_discounts",
			"commera.taxes.business.attach_on_confirmation",
		],
		"validate": [
			"commera.discounts.pricing.apply_code_discounts",
			"commera.checkout.paid_checkout.restore_accepted_addresses",
			"commera.taxes.business.validate_identity_fields",
			"commera.gift_cards.recipient.validate_doc_gift_card_recipients",
		],
		"after_insert": "commera.discounts.usage.record_discount_uses",
		"on_update": "commera.events.catalog_events.on_unconfirmed_order_change",
		"on_discard": "commera.events.catalog_events.on_unconfirmed_order_change",
		"on_submit": [
			"commera.orders.status.update_so_status_from_related_doc",
			"commera.events.catalog_events.on_sales_order_stock_reservation",
			"commera.storefront.cache.bump_stock",
			"commera.orders.confirmation.on_sales_order_submit",
		],
		"on_cancel": [
			"commera.orders.status.update_so_status_from_related_doc",
			"commera.events.order_events.on_sales_order_cancel",
			"commera.events.catalog_events.on_sales_order_stock_reservation",
			"commera.storefront.cache.bump_stock",
		],
		"on_update_after_submit": [
			"commera.events.order_events.on_sales_order_update_after_submit",
			"commera.orders.status.update_so_status_from_related_doc",
		],
		"on_change": "commera.orders.status.update_so_status_when_closed",
		"on_trash": [
			"commera.analytics.events.unlink_deleted_order",
			"commera.events.catalog_events.on_unconfirmed_order_change",
		],
		"on_late_payment": "commera.commera_payment_gateways.late_payments.notify_store_owners",
	},
	"Stock Ledger Entry": {
		"after_insert": [
			"commera.emails.back_in_stock.send_product_back_in_stock_email",
			"commera.events.catalog_events.on_stock_ledger_entry_insert",
			"commera.storefront.cache.bump_stock",
		],
		"on_submit": "commera.storefront.cache.bump_stock",
		"on_cancel": "commera.storefront.cache.bump_stock",
	},
	"Bin": {
		"on_update": "commera.storefront.cache.bump_stock",
	},
	"Warehouse": {
		"on_update": "commera.storefront.cache.bump_stock",
		"on_trash": "commera.storefront.cache.bump_stock",
	},
	"Item": {
		"validate": "commera.catalog.collection_products.sync_collections",
		"on_update": [
			"commera.events.catalog_events.on_item_update",
			"commera.catalog.base_prices.clear_sales_uom_cache",
			"commera.discounts.preview.clear_item_tax_cache",
			"commera.storefront.cache.bump_catalog",
		],
		"on_change": [
			"commera.search.source_sync.on_source_change",
			"commera.catalog.base_prices.clear_sales_uom_cache",
			"commera.discounts.preview.clear_item_tax_cache",
			"commera.storefront.cache.bump_catalog",
		],
		"after_rename": [
			"commera.search.source_sync.on_source_rename",
			"commera.storefront.cache.bump_catalog",
		],
	},
	# ERPNext sets the Item's default manufacturer part number with db.set_value, which skips Item hooks.
	"Item Manufacturer": {
		"on_update": "commera.storefront.cache.bump_catalog",
		"on_trash": "commera.storefront.cache.bump_catalog",
	},
	"Item Attribute": {
		"on_update": "commera.storefront.cache.bump_catalog",
	},
	"Style Attribute Configurator": {
		"after_insert": "commera.catalog.collection_products.add_configurator_to_collections",
		"on_trash": "commera.catalog.collection_products.remove_configurator_from_collections",
		"on_change": [
			"commera.search.source_sync.on_source_change",
			"commera.storefront.cache.bump_catalog",
		],
		"after_rename": [
			"commera.search.source_sync.on_source_rename",
			"commera.storefront.cache.bump_catalog",
		],
	},
	"Item Price": {
		"validate": "commera.gift_cards.products.validate_gift_card_item_price",
		"on_update": [
			"commera.events.catalog_events.on_item_price_change",
			"commera.search.price_sync.on_item_price_change",
			"commera.catalog.base_prices.clear_template_price_cache",
			"commera.storefront.cache.bump_prices",
		],
		"on_trash": [
			"commera.events.catalog_events.on_item_price_change",
			"commera.search.price_sync.on_item_price_change",
			"commera.catalog.base_prices.clear_template_price_cache",
			"commera.storefront.cache.bump_prices",
		],
		"after_rename": [
			"commera.search.price_sync.on_item_price_rename",
			"commera.catalog.base_prices.clear_template_price_cache",
			"commera.storefront.cache.bump_prices",
		],
	},
	"POS Invoice": {
		"on_submit": "commera.catalog.stock.clear_pos_invoice_cache",
		"on_cancel": "commera.catalog.stock.clear_pos_invoice_cache",
		"on_update_after_submit": "commera.catalog.stock.clear_pos_invoice_cache",
	},
	"Commera Discount": {
		"on_update": [
			"commera.discounts.selection.clear_automatic_discounts_cache",
			"commera.storefront.cache.bump_discounts",
		],
		"on_trash": [
			"commera.discounts.selection.clear_automatic_discounts_cache",
			"commera.storefront.cache.bump_discounts",
		],
	},
	"Automation Action": {
		"validate": "commera.automation.compat.check_flow_author",
		"before_discard": "commera.automation.compat.check_flow_author",
		"on_trash": "commera.automation.compat.check_flow_author",
	},
	"Automation Flow": {
		"validate": "commera.automation.compat.check_flow_author",
		"before_rename": "commera.automation.compat.check_flow_author",
		"before_discard": "commera.automation.compat.check_flow_author",
		"on_update": "commera.automation.reference_flows.sync_abandoned_checkout_email_on_flow_update",
	},
	"Style Attribute Variant": {
		"on_update": [
			"commera.search.sync.on_update",
			"commera.events.catalog_events.on_style_attribute_variant_update",
			"commera.storefront.cache.bump_catalog",
		],
		"after_rename": [
			"commera.search.sync.after_rename",
			"commera.storefront.cache.bump_catalog",
		],
		"on_trash": [
			"commera.search.sync.on_trash",
			"commera.events.catalog_events.on_style_attribute_variant_trash",
			"commera.localization.content.delete_translations",
			"commera.storefront.cache.bump_catalog",
		],
	},
	"Content Translation": {
		"on_update": [
			"commera.search.translations.on_translation_change",
			"commera.storefront.cache.bump_catalog_and_shop",
		],
		"on_trash": [
			"commera.search.translations.on_translation_change",
			"commera.storefront.cache.bump_catalog_and_shop",
		],
	},
	"Commera Menu": {
		"on_update": [
			"commera.events.catalog_events.on_menu_change",
			"commera.commera.doctype.commera_menu.menu_links.clear_menu_tree_cache",
		],
		"on_trash": [
			"commera.events.catalog_events.on_menu_change",
			"commera.localization.content.delete_translations",
			"commera.commera.doctype.commera_menu.menu_links.clear_menu_tree_cache",
		],
	},
	"Commera Collection": {
		"on_update": [
			"commera.search.sync.on_update",
			"commera.events.catalog_events.on_menu_change",
			"commera.commera.doctype.commera_menu.menu_links.clear_menu_tree_cache",
			"commera.storefront.cache.bump_catalog_and_shop",
		],
		"after_rename": [
			"commera.search.sync.after_rename",
			"commera.commera.doctype.commera_menu.menu_links.clear_menu_tree_cache",
			"commera.storefront.cache.bump_catalog_and_shop",
		],
		"on_trash": [
			"commera.search.sync.on_trash",
			"commera.events.catalog_events.on_menu_change",
			"commera.localization.content.delete_translations",
			"commera.commera.doctype.commera_menu.menu_links.clear_menu_tree_cache",
			"commera.storefront.cache.bump_catalog_and_shop",
		],
	},
	"Product Review": {
		"on_update": "commera.storefront.cache.bump_reviews",
		"on_trash": "commera.storefront.cache.bump_reviews",
	},
	"Commera Market": {
		"on_update": "commera.storefront.cache.bump_prices_and_shop",
		"on_trash": "commera.storefront.cache.bump_prices_and_shop",
	},
	"Currency Exchange": {
		"on_update": "commera.storefront.cache.bump_prices",
		"on_trash": "commera.storefront.cache.bump_prices",
	},
	"Shop Theme": {
		"on_update": "commera.storefront.cache.bump_theme",
		"on_trash": "commera.storefront.cache.bump_theme",
	},
	"Shop Theme Settings": {
		"on_update": "commera.storefront.cache.bump_theme",
	},
	"Shop Theme File": {
		"on_update": "commera.storefront.cache.bump_theme",
		"on_trash": "commera.storefront.cache.bump_theme",
	},
	"Theme Layout": {
		"on_update": "commera.storefront.cache.bump_theme",
		"on_trash": "commera.storefront.cache.bump_theme",
	},
	"Commera Standard Settings": {
		"on_update": "commera.storefront.cache.bump_theme",
	},
	"Payment Gateway Profile": {
		"on_update": "commera.storefront.cache.bump_shop",
		"on_trash": "commera.storefront.cache.bump_shop",
	},
	"Brand": {
		"on_update": "commera.storefront.cache.bump_catalog",
		"on_trash": "commera.storefront.cache.bump_catalog",
	},
	"Sales Invoice": {
		"before_mapping": "commera.checkout.item_price_guard.refuse_cart_quotation_invoice",
		"after_mapping": "commera.taxes.business.copy_pickup_gst_on_mapping",
		"before_insert": "commera.orders.naming.set_return_series",
		"before_validate": [
			"commera.gift_cards.checkout.sync_gift_card_flags",
			"commera.discounts.pricing.remove_code_discounts",
			"commera.taxes.business.preserve_invoice_pickup_gst",
		],
		"validate": [
			"commera.discounts.pricing.apply_code_discounts",
			"commera.checkout.paid_checkout.restore_accepted_addresses",
			"commera.taxes.business.validate_identity_fields",
			"commera.gift_cards.gl.ensure_sales_invoice_gift_card_discount_accounts",
		],
		"on_submit": [
			"commera.orders.status.update_so_status_from_related_doc",
			"commera.gift_cards.gl.reconcile_discounted_gift_card_invoice_gl",
		],
		"on_cancel": "commera.gift_cards.gl.cancel_discounted_gift_card_invoice_gl",
	},
	"Payment Entry": {"on_submit": "commera.commera_payment_gateways.payment_entry.on_submit"},
	"Translation": {
		"on_update": "commera.localization.boot_translations.clear_translation_version",
		"on_trash": "commera.localization.boot_translations.clear_translation_version",
	},
	"Delivery Note": {
		"before_insert": "commera.orders.naming.set_return_series",
		"before_validate": "commera.discounts.pricing.remove_code_discounts",
		"validate": "commera.discounts.pricing.apply_code_discounts",
		"after_insert": "commera.orders.status.update_so_status_from_related_doc",
		"on_submit": [
			"commera.orders.status.update_so_status_from_related_doc",
			"commera.orders.credit_notes.on_return_note_submit",
		],
		"on_cancel": "commera.orders.status.update_so_status_from_related_doc",
		"on_trash": "commera.orders.status.update_so_status_from_related_doc",
	},
	"Shipment": {
		"validate": "commera.orders.shipments.validate",
		"before_update_after_submit": "commera.orders.shipments.before_update_after_submit",
		"on_update": "commera.orders.shipments.on_update",
		"on_submit": "commera.orders.shipments.on_submit",
		"on_update_after_submit": "commera.orders.shipments.on_update_after_submit",
		"before_cancel": "commera.orders.shipments.before_cancel",
		"on_cancel": "commera.orders.shipments.on_cancel",
	},
}

jinja = {
	"filters": ["commera.orders.returns.can_return"],
	"methods": [
		"commera.analytics.ai_referrers.get_ai_assistant_sources",
		"commera.b2b.settings.get_b2b_context",
		"commera.storefront.branding.get_brand_assets",
		"commera.storefront.branding.get_configured_brand_assets",
		"commera.builder_themes.head.commera_builder_head",
		"commera.gift_cards.settings.get_gift_card_context",
		"commera.checkout.guest.is_guest_checkout_enabled",
		"commera.localization.cart_currency.get_cart_currency",
		"commera.localization.formatter.email_money",
		"commera.localization.get_country_choices",
		"commera.localization.get_localization",
		"commera.localization.get_market_place",
		"commera.localization.switch_url",
		"commera.localization.url",
		"commera.orders.print_views.get_commera_print_view",
		"commera.taxes.service.get_store_tax_context",
		"commera.shop_themes.theme_css.format_theme_css",
		"commera.localization.currency_signs.get_currency_symbol",
		"commera.search.result_card.get_search_result_fields",
		"commera.search.typeahead.get_typeahead",
		"commera.sdk.format.product_url",
		"commera.discovery.seo_jinja",
		"commera.storefront.shop_data.get_header_data",
		"commera.storefront.shop_data.get_storefront_menu",
		"commera.storefront.frame.get_shop_details",
		"commera.storefront.frame.get_storefront_footer",
		"commera.shop_themes.jinja_helpers.shop_theme_asset_url",
		"commera.shop_themes.jinja_helpers.shop_theme_config",
		"commera.shop_themes.jinja_helpers.format_shop_theme_css",
		"commera.shop_themes.jinja_helpers.get_theme_editor_url",
		"commera.shop_themes.sections.render_layout",
		"commera.shop_themes.storefront_header.render_storefront_header",
		"commera.storefront.plugins.format_plugin_includes",
		"commera.storefront.plugins.plugin_slot",
	],
}

update_website_context = [
	"commera.storefront.website_context.update_website_context",
	"commera.platform.roles.redirect_commera_users_from_desk",
	"commera.setup.onboarding.redirect_from_desk_before_setup",
]

# GDPR erasure: the event log stores the signed-in email as plain Data, so core is told which column to redact.
user_data_fields = [
	{
		"doctype": "Storefront Analytics Event",
		"filter_by": "visitor_user",
		"redact_fields": ["visitor_user"],
	},
	{
		"doctype": "Commera Abandoned Checkout",
		"filter_by": "email",
		"redact_fields": ["email", "customer_name", "user"],
	},
	{
		"doctype": "Commera Webhook Log",
		"filter_by": "owner",
		"partial": 1,
	},
]

# Deliberately NOT frappe's `sqlite_search` hook: it enlists a global `*` doc_events probe on every save.


ignore_links_on_delete = [
	"Bulk Image Upload Log",
	"Bulk Style Attribute Configurator Creation Log",
	"Commera Abandoned Checkout",
	"Commera Event",
	"Commera Event Delivery",
	"Commera Webhook Log",
	"Commera Push Device",
	"Commera Push Log",
	# A use is never given back, so its row outlives a deleted order.
	"Commera Discount Use",
	# Lets a record go even when its app does not hook delete_translations on on_trash.
	"Content Translation",
]

# Apps
# ------------------


# `name` must stay the app name: frappe.apps.get_route matches on it to resolve /apps tiles.
add_to_apps_screen = [
	{
		"name": "commera",
		"logo": "/assets/commera/images/commera.svg",
		"title": "Commera",
		"route": "/commera",
		"has_permission": "commera.platform.roles.has_app_permission",
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/commera/css/commera.css"
# app_include_js = "/assets/commera/js/commera.js"

# include js, css files in header of web template
# web_include_css = "/assets/commera/css/commera.css"
# web_include_js = "/assets/commera/js/commera.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "commera/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Desk module icons
app_include_icons = ["/assets/commera/icons/module-icons.svg"]

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "commera.utils.jinja_methods",
# 	"filters": "commera.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "commera.install.before_install"
# after_install = "commera.install.after_install"

# Uninstallation
# ------------

# after_uninstall = "commera.uninstall.after_uninstall"

# Integration Setup
# ------------------

# before_app_install = "commera.utils.before_app_install"
# after_app_install = "commera.utils.after_app_install"

# Integration Cleanup
# -------------------

# before_app_uninstall = "commera.utils.before_app_uninstall"
# after_app_uninstall = "commera.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "commera.notifications.get_notification_config"

# Permissions
# -----------

permission_query_conditions = {
	"Commera Custom Plugin": "commera.commera.doctype.commera_custom_plugin.commera_custom_plugin.get_permission_query_conditions",
}

has_permission = {
	"Commera Custom Plugin": "commera.commera.doctype.commera_custom_plugin.commera_custom_plugin.has_permission",
	"Studio App": "commera.commera.doctype.commera_custom_plugin.commera_custom_plugin.has_studio_permission",
	"Studio App File": "commera.commera.doctype.commera_custom_plugin.commera_custom_plugin.has_studio_permission",
	"Studio Component": "commera.commera.doctype.commera_custom_plugin.commera_custom_plugin.has_studio_permission",
	"Studio Page": "commera.commera.doctype.commera_custom_plugin.commera_custom_plugin.has_studio_permission",
}

# DocType Class
# ---------------
# Override standard doctype classes


extend_doctype_class = {
	"Mode of Payment": ["commera.gift_cards.mode_of_payment.GiftCardModeOfPayment"],
	"Payment Entry": ["commera.commera_payment_gateways.payment_entry.OrderPaymentEntry"],
	"Shipping Rule": ["commera.shipping.shipping_rule.StoreShippingRule"],
	"User Invitation": ["commera.emails.user_invitation.StoreUserInvitation"],
}

# Document Events
# ---------------

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"commera.tasks.all"
# 	],
# 	"daily": [
# 		"commera.tasks.daily"
# 	],
# 	"hourly": [
# 		"commera.tasks.hourly"
# 	],
# 	"weekly": [
# 		"commera.tasks.weekly"
# 	],
# 	"monthly": [
# 		"commera.tasks.monthly"
# 	],
# }

# Testing
# -------

before_tests = "commera.setup.testing.before_tests"

# Run after a store order is confirmed and committed. Each gets the Sales Order name.
commera_order_confirmed = [
	"commera.taxes.verification.schedule_gstin_check",
	"commera.events.push.schedule_low_stock_check",
	"commera.gift_cards.fulfillment.on_order_confirmed",
]

# Overriding Methods
# ------------------------------

override_whitelisted_methods = {
	# Carriers set up before the move still post to the bwh_shipping URL; drop once they use the new one.
	"bwh_shipping.bwh_shipping.webhook.handle": "commera.shipping.webhook.handle",
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "commera.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Job Events
# ----------
# before_job = ["commera.utils.before_job"]
# after_job = ["commera.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Automatically update python controller files with type annotations for this app.
export_python_type_annotations = True

default_log_clearing_doctypes = {"Commera Event": 14, "Commera Webhook Log": 30, "Commera Push Log": 30}

scheduler_events = {
	# Cron entries still only fire on the scheduler tick (scheduler_tick_interval, 4 minutes by default),
	# so a retry due after 1 minute really runs up to a tick later.
	"cron": {
		"* * * * *": ["commera.events.delivery.run_due_deliveries"],
		"*/5 * * * *": [
			"commera.abandoned_checkout.tracker.sweep_abandoned_checkouts",
			"commera.gift_cards.redemption.expire_overdue_holds",
		],
		"*/15 * * * *": ["commera.gift_cards.ledger.activate_scheduled_gift_cards"],
	},
	"hourly": [
		"commera.events.order_events.sweep_missed_cod_payments",
	],
	# Per-site hash offset avoids every site on a shared Frappe Cloud server hitting the exchange at :00.
	"hourly_maintenance": [
		"commera.cloud.link.queue_link_if_pending",
	],
	# Long queue, not the short one: sync_status() is a gateway round-trip per pending request, so a
	# slow gateway would otherwise sit on a worker the whole storefront shares.
	"hourly_long": [
		"commera.checkout.jobs.sync_pending_gateway_payments",
	],
	"daily": [
		"commera.emails.back_in_stock.delete_notified_oos",
		"commera.checkout.jobs.delete_old_draft_quotations",
		"commera.commera.doctype.commera_cart.commera_cart.delete_abandoned_guest_carts",
		"commera.abandoned_checkout.tracker.cleanup_old_abandoned_checkouts",
		"commera.search.build.rebuild_index_nightly",
		"commera.discovery.og.generator.clear_old_cards",
		"commera.gift_cards.ledger.expire_overdue_gift_cards",
	],
}

email_as_user_id_in_tests = True
