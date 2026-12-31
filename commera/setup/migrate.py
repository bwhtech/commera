"""What install and migrate do to a site, in order. Each step lives in the module of its domain."""

from collections.abc import Callable
from typing import NamedTuple

from frappe.model.sync import sync_for
from frappe.utils.nestedset import get_root_of

from commera.automation.flow_skills import enable_commera_flow_skill
from commera.automation.reference_flows import ensure_abandoned_checkout_flow
from commera.catalog.collection_products import add_store_collections_parent
from commera.catalog.store_options import add_install_store_options
from commera.commera.doctype.commera_menu.legacy_menus import add_default_menus, seed_footer_when_empty
from commera.commera.doctype.commera_settings.navbar.navbar_manager import seed_menu_when_empty
from commera.commera_payment_gateways.connectors import validate_connectors
from commera.commera_payment_gateways.payment_modes import create_payment_modes
from commera.discovery.robots import setup_robots_txt
from commera.emails.notifications import seed_customer_emails
from commera.gift_cards.accounting import ensure_gift_card_accounting_if_enabled
from commera.importers.webshop import release_payment_gateways_module
from commera.localization.languages import seed_default_storefront_language
from commera.orders.naming import add_naming_series
from commera.orders.print_views import set_default_invoice_print_format
from commera.platform.phone_app import ensure_oauth_client
from commera.platform.roles import add_commera_roles
from commera.plugins.registry import print_plugin_problems
from commera.plugins.user import add_plugin_user
from commera.plugins.validation import validate_plugins
from commera.search.setup import ensure_storefront_search_index, populate_search_settings
from commera.setup.customizations import create_customizations
from commera.setup.indexes import ensure_performance_indexes
from commera.setup.onboarding import set_default_app
from commera.shipping.providers import get_offline_profile, validate_providers
from commera.shop_themes.doctype.shop_theme_settings.shop_theme_settings import (
	seed_default_routes,
	set_default_theme,
)
from commera.storefront.plugins import sync_storefront_apps


class Step(NamedTuple):
	run: Callable
	on_install: bool = True
	on_migrate: bool = True


def on_install(run: Callable) -> Step:
	return Step(run, on_migrate=False)


def on_migrate(run: Callable) -> Step:
	return Step(run, on_install=False)


def sync_doctypes():
	"""install_app syncs before commera is in installed_apps, so it skips our importable_doctypes hook."""
	sync_for("commera")


def add_collections_parent():
	# A fresh site has no Item Group root until ERPNext's setup wizard creates it.
	if get_root_of("Item Group"):
		add_store_collections_parent()


STEPS = (
	on_install(sync_doctypes),
	on_install(release_payment_gateways_module),
	Step(create_customizations),
	Step(ensure_performance_indexes),
	on_migrate(sync_storefront_apps),
	Step(create_payment_modes),
	Step(ensure_gift_card_accounting_if_enabled),
	Step(add_commera_roles),
	on_install(add_naming_series),
	Step(seed_customer_emails),
	Step(ensure_abandoned_checkout_flow),
	on_install(set_default_invoice_print_format),
	Step(populate_search_settings),
	Step(ensure_storefront_search_index),
	on_install(seed_default_storefront_language),
	Step(setup_robots_txt),
	Step(ensure_oauth_client),
	Step(seed_default_routes),
	on_install(set_default_theme),
	on_install(seed_menu_when_empty),
	on_install(add_default_menus),
	on_install(seed_footer_when_empty),
	on_install(add_install_store_options),
	on_install(add_collections_parent),
	Step(add_plugin_user),
	on_install(set_default_app),
	on_install(enable_commera_flow_skill),
	on_install(get_offline_profile),
	on_migrate(validate_plugins),
	on_migrate(print_plugin_problems),
	on_migrate(validate_providers),
	on_migrate(validate_connectors),
)


def after_install():
	for step in STEPS:
		if step.on_install:
			step.run()


def after_migrate():
	for step in STEPS:
		if step.on_migrate:
			step.run()
