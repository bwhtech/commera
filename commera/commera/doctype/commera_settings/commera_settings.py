# Copyright (c) 2025, company@bwhstudios.com and contributors
# For license information, please see license.txt

import re

import frappe
from frappe.model.document import Document
from frappe.utils import get_url_to_form
from frappe.website.utils import clear_cache as clear_website_cache

from commera.checkout.cod import COD_CHARGE_ACCOUNT, ensure_cod_charge_account
from commera.commera.doctype.commera_settings.headless_storefront import sync_headless_oauth_client
from commera.commera_payment_gateways.connectors import get_available_payment_modes
from commera.discovery.robots import is_robots_txt_managed, setup_robots_txt
from commera.emails.notifications import validate_customer_emails
from commera.localization.languages import (
	MAX_STOREFRONT_LANGUAGES,
	StorefrontLanguages,
	get_default_language_code,
)
from commera.localization.market_setup import validate_markets_for_store, validate_store_tax_template
from commera.localization.markets import clear_market_cache, find_market_by_prefix
from commera.platform.store_config import get_store_currency
from commera.search.build import enqueue_full_rebuild
from commera.search.engine_cache import clear_search_engine, get_engine_class
from commera.search.http_client import SearchServerError
from commera.search.price_seq import bump_price_seq_after_commit
from commera.search.record_builder import ALLOWED_CONTENT_DOCTYPES, is_indexable_content_field
from commera.search.remote_engine import RemoteSearchEngine
from commera.search.result_card import (
	MANDATORY_RESULT_FIELDS,
	MAX_RESULT_FIELDS,
	MIN_RESULT_FIELDS,
	RESULT_CARD_CATALOG,
)
from commera.search.sync import enqueue_upsert_many
from commera.search.translations import search_languages_changed
from commera.storefront.cache import bump_catalog, bump_prices_and_shop
from commera.storefront.plugins import clear_storefront_plugin_cache, get_enabled_storefront_apps

# Theme colors land inside a <style> block, where HTML escaping is no defence: only a hex value is safe.
HEX_COLOR = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
THEME_COLOR_DEFAULTS = {
	"primary_color": "#b91c1c",
	"primary_hover_color": "#991b1b",
	"link_color": "#7f1d1d",
	"link_hover_color": "#991b1b",
	"accent_color": "#b91c1c",
	"border_accent_color": "#b91c1c",
	"button_bg_color": "#b91c1c",
	"strikethrough_color": "#b91c1c",
	"badge_bg_color": "#b91c1c",
	"heading_accent_color": "#991b1b",
	"brand_text_color": "#b91c1c",
	"secondary_accent_color": "#991b1b",
	"form_accent_color": "#b91c1c",
	"focus_ring_color": "#b91c1c",
	"footer_bg_color": "#111827",
	"footer_text_color": "#ffffff",
}

MAX_CONTENT_FIELDS = 15


class CommeraSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from commera.commera.doctype.commera_email.commera_email import CommeraEmail
		from commera.commera.doctype.commera_storefront_app.commera_storefront_app import (
			CommeraStorefrontApp,
		)
		from commera.commera.doctype.commera_storefront_language.commera_storefront_language import (
			CommeraStorefrontLanguage,
		)
		from commera.commera.doctype.footer_section_mapping.footer_section_mapping import (
			FooterSectionMapping,
		)
		from commera.commera.doctype.item_group_map.item_group_map import ItemGroupMap
		from commera.commera.doctype.return_reason.return_reason import ReturnReason
		from commera.commera.doctype.search_content_field.search_content_field import (
			SearchContentField,
		)
		from commera.commera.doctype.search_result_field.search_result_field import (
			SearchResultField,
		)

		accent_color: DF.Color | None
		ai_crawlers: DF.Literal["Allow all", "Block AI training", "Block all AI crawlers"]
		allow_guest_checkout: DF.Check
		attribute_name_field: DF.Data | None
		badge_bg_color: DF.Color | None
		based_on_attribute: DF.Link | None
		border_accent_color: DF.Color | None
		brand_logo: DF.AttachImage | None
		brand_text_color: DF.Color | None
		button_bg_color: DF.Color | None
		charge_account_head: DF.Link | None
		cod_charge: DF.Currency
		cod_charge_applicable_below: DF.Currency
		cod_enabled: DF.Check
		company: DF.Link
		contact_email: DF.Data | None
		contact_phone: DF.Data | None
		copyright_text: DF.Data | None
		create_variants_automatically_on_configurator_creation: DF.Check
		customer_emails: DF.Table[CommeraEmail]
		default_item_tax_template: DF.Link | None
		default_meta_description: DF.SmallText | None
		default_price_list: DF.Link | None
		default_storefront_language: DF.Link | None
		default_tax_template: DF.Link | None
		default_share_image: DF.AttachImage | None
		ecommerce_item_group_mapping: DF.Table[ItemGroupMap]
		ecommerce_warehouse: DF.Link | None
		enable_webmcp: DF.Check
		facebook_url: DF.Data | None
		favicon: DF.Attach | None
		focus_ring_color: DF.Color | None
		footer_bg_color: DF.Color | None
		footer_logo: DF.AttachImage | None
		footer_sections: DF.Table[FooterSectionMapping]
		footer_text_color: DF.Color | None
		form_accent_color: DF.Color | None
		heading_accent_color: DF.Color | None
		headless_oauth_client: DF.Link | None
		headless_storefront_url: DF.Data | None
		homepage_meta_description: DF.SmallText | None
		homepage_meta_title: DF.Data | None
		homepage_og_image: DF.AttachImage | None
		instagram_url: DF.Data | None
		link_color: DF.Color | None
		link_hover_color: DF.Color | None
		llms_txt: DF.Code | None
		logo_url: DF.Data | None
		newsletter_description: DF.Text | None
		newsletter_title: DF.Data | None
		onboarding_completed: DF.Check
		payment_methods_image: DF.AttachImage | None
		primary_color: DF.Color | None
		primary_hover_color: DF.Color | None
		prices_include_tax: DF.Literal["", "Yes", "No"]
		tax_account: DF.Link | None
		taxes_enabled: DF.Check
		print_format: DF.Link | None
		product_list_meta_description: DF.SmallText | None
		product_list_meta_title: DF.Data | None
		product_list_og_image: DF.AttachImage | None
		products_per_page: DF.Literal["12", "24", "48"]
		reason_for_return: DF.Table[ReturnReason]
		return_period: DF.Int
		sale_price_list: DF.Link | None
		search_content_fields: DF.Table[SearchContentField]
		search_engine: DF.Literal["SQLite"]
		search_index_prefix: DF.Data | None
		search_server_api_key: DF.Password | None
		search_server_url: DF.Data | None
		search_result_fields: DF.Table[SearchResultField]
		secondary_accent_color: DF.Color | None
		seo_title_template: DF.Data | None
		shipping_rule: DF.Link | None
		sitemap_urls_per_page: DF.Int
		snapchat_url: DF.Data | None
		store_category: DF.Data | None
		store_name: DF.Data | None
		store_pickup_enabled: DF.Check
		store_setup_error: DF.SmallText | None
		store_setup_status: DF.Literal["", "running", "done", "failed"]
		storefront_apps: DF.Table[CommeraStorefrontApp]
		storefront_languages: DF.Table[CommeraStorefrontLanguage]
		storefront_published: DF.Check
		strikethrough_color: DF.Color | None
		tiktok_url: DF.Data | None
		twitter_handle: DF.Data | None
		twitter_url: DF.Data | None
		vat_certificate_image: DF.AttachImage | None
		working_hours: DF.Data | None
	# end: auto-generated types

	pass

	def validate(self):
		from commera.b2b.settings import validate_wholesale_list

		self.validate_price_list_currencies()
		if self.has_value_changed("b2b_default_price_list"):
			validate_wholesale_list(self.get("b2b_default_price_list"))
		self.validate_a_payment_method_is_available()
		self.set_charge_account()
		self.validate_search_content_fields()
		self.validate_search_result_fields()
		self.validate_search_engine()
		self.validate_storefront_languages()
		self.validate_theme_colors()
		validate_markets_for_store(self)
		validate_store_tax_template(self)
		validate_customer_emails(self)
		sync_headless_oauth_client(self)

	def validate_theme_colors(self):
		for fieldname in THEME_COLOR_DEFAULTS:
			value = self.get(fieldname)
			if value and not HEX_COLOR.match(value):
				frappe.throw(
					frappe._("{0} must be a hex color, such as #b91c1c.").format(
						self.meta.get_label(fieldname)
					),
					frappe.ValidationError,
				)

	def validate_price_list_currencies(self):
		currency = get_store_currency(self.company)
		for fieldname in ("default_price_list", "sale_price_list"):
			if self.has_value_changed(fieldname) and (price_list := self.get(fieldname)):
				validate_price_list_currency(price_list, currency, self.meta.get_label(fieldname))

	def validate_a_payment_method_is_available(self):
		if self.cod_enabled or get_available_payment_modes():
			return
		frappe.throw(
			frappe._("Enable cash on delivery or at least one Payment Gateway Profile before saving.")
		)

	def set_charge_account(self):
		if self.charge_account_head:
			account = frappe.db.get_value(
				"Account", self.charge_account_head, ["company", "account_name"], as_dict=True
			)
			if (
				not account
				or account.company == self.company
				or not account.account_name.startswith(COD_CHARGE_ACCOUNT)
			):
				return
		elif not self.cod_charge:
			return
		self.charge_account_head = ensure_cod_charge_account(self.company)

	def validate_search_content_fields(self):
		rows = self.search_content_fields or []
		if len(rows) > MAX_CONTENT_FIELDS:
			frappe.throw(
				frappe._("You can index at most {0} search content fields.").format(MAX_CONTENT_FIELDS)
			)
		pairs = [(row.search_doctype, row.field) for row in rows]
		if len(pairs) != len(set(pairs)):
			frappe.throw(frappe._("Duplicate search content fields are not allowed."))

	def validate_storefront_languages(self):
		codes = [row.language for row in self.storefront_languages or []]
		if len(codes) != len(set(codes)):
			frappe.throw(frappe._("Each storefront language can be listed only once."))

		default = get_default_language_code(self)
		if len({default, *codes}) > MAX_STOREFRONT_LANGUAGES:
			frappe.throw(
				frappe._("A storefront can have at most {0} languages.").format(MAX_STOREFRONT_LANGUAGES)
			)

		# Shoppers always see the default language, so its row cannot stay unpublished.
		for row in self.storefront_languages or []:
			if row.language == default:
				row.published = 1
		if storefront_languages_changed(self.get_doc_before_save(), self):
			validate_no_market_url(default, codes)

	def validate_search_engine(self):
		engine = get_engine_class(self.get("search_engine"))
		if not issubclass(engine, RemoteSearchEngine):
			return
		try:
			engine.check_connection(
				self.get("search_server_url"),
				self.get_password("search_server_api_key", raise_exception=False),
			)
		except SearchServerError as error:
			frappe.throw(frappe._("Cannot connect to {0}: {1}").format(engine.NAME, error))

	def validate_search_result_fields(self):
		"""Reject an invalid result-card config; an empty table falls back to the default layout."""
		rows = self.search_result_fields or []
		if not rows:
			return

		fields = [row.field for row in rows]

		unknown = [field for field in fields if field not in RESULT_CARD_CATALOG]
		if unknown:
			frappe.throw(frappe._("Unknown search result card field(s): {0}").format(", ".join(unknown)))

		if len(fields) != len(set(fields)):
			frappe.throw(frappe._("Each search result card field can be listed only once."))

		enabled = [row.field for row in rows if row.show]
		disabled_mandatory = [field for field in MANDATORY_RESULT_FIELDS if field not in enabled]
		if disabled_mandatory:
			labels = ", ".join(RESULT_CARD_CATALOG[field] for field in disabled_mandatory)
			frappe.throw(frappe._("These search result card fields must stay enabled: {0}").format(labels))

		if not MIN_RESULT_FIELDS <= len(enabled) <= MAX_RESULT_FIELDS:
			frappe.throw(
				frappe._("Enable between {0} and {1} search result card fields.").format(
					MIN_RESULT_FIELDS, MAX_RESULT_FIELDS
				)
			)

	@frappe.whitelist()
	def get_result_card_field_options(self):
		"""Newline-joined catalog keys for the Search Result Field grid Select."""
		return "\n".join(RESULT_CARD_CATALOG)

	@frappe.whitelist()
	def get_content_field_options(self, search_doctype: str):
		"""Newline-joined indexable field names of `search_doctype` for the Search Content Field Select."""
		if search_doctype not in ALLOWED_CONTENT_DOCTYPES:
			return ""
		fields = [
			field.fieldname
			for field in frappe.get_meta(search_doctype).fields
			if field.fieldname and is_indexable_content_field(search_doctype, field.fieldname)
		]
		return "\n".join(["", *fields])

	def warn_about_own_robots_txt(self, before):
		"""An admin's own robots.txt is never rewritten, so a new AI crawler policy has no effect."""
		if before is None or not self.has_value_changed("ai_crawlers") or is_robots_txt_managed():
			return
		frappe.msgprint(
			frappe._(
				"Website Settings has its own robots.txt, so the AI Crawlers policy is not applied. Clear robots.txt in Website Settings to let Commera write it."
			),
			title=frappe._("robots.txt not changed"),
			indicator="orange",
		)

	def on_update(self):
		before = self.get_doc_before_save()
		if get_enabled_storefront_apps(before) != get_enabled_storefront_apps(self):
			clear_storefront_plugin_cache()
			clear_website_cache()
		elif storefront_languages_changed(before, self):
			# Cached guest pages carry the old language list.
			clear_website_cache()
		if storefront_languages_changed(before, self) or self.has_value_changed("ai_crawlers"):
			self.warn_about_own_robots_txt(before)
			setup_robots_txt(StorefrontLanguages.from_settings(self))
		if frappe.flags.in_install or frappe.flags.in_migrate:
			return
		if before is None:
			return
		old_pairs = [(row.search_doctype, row.field) for row in (before.search_content_fields or [])]
		new_pairs = [(row.search_doctype, row.field) for row in (self.search_content_fields or [])]
		if self.store_prices_changed(before):
			bump_price_seq_after_commit()
		if any(
			self.has_value_changed(field)
			for field in (
				"taxes_enabled",
				"default_tax_template",
				"default_item_tax_template",
				"prices_include_tax",
			)
		):
			clear_market_cache()
			bump_prices_and_shop()
		if self.search_engine_changed(before):
			# Build the newly chosen index. Until it exists, the frappe.qb grid serves every search.
			clear_search_engine()
			get_engine_class(self.get("search_engine"))().enqueue_full_rebuild(deduplicate=True)
		elif (
			old_pairs != new_pairs
			or search_languages_changed(before, self)
			or self.store_prices_changed(before)
		):
			enqueue_full_rebuild(deduplicate=True)

	def store_prices_changed(self, before):
		"""The index holds the card prices of the store's lists."""
		return any(
			before.get(field) != self.get(field) for field in ("sale_price_list", "default_price_list")
		)

	def search_engine_changed(self, before):
		fields = ("search_engine", "search_server_url", "search_index_prefix")
		return any(before.get(field) != self.get(field) for field in fields)

	def get_default_price_list(self):
		return self.default_price_list

	def get_sale_price_list(self):
		return self.sale_price_list

	# run_doc_method checks only read, which every logged-in user holds on this Single.
	@frappe.whitelist(methods=["POST"])
	def enqueue_publish_all_variants(self, attribute: str):
		self.check_permission("write")
		log = create_configurator_log()
		frappe.enqueue(
			"commera.commera.doctype.commera_settings.commera_settings.generate_configurators_for_all_templates",
			queue="long",
			enqueue_after_commit=True,
			attribute=attribute,
			log_name=log.name,
		)
		link = get_url_to_form("Bulk Style Attribute Configurator Creation Log", log.name)

		return frappe._(f"Creating configurators. <a href='{link}'>View Log</a>")

	@frappe.whitelist(methods=["POST"])
	def sync_item_group_mapping_to_ecommerce_items(self):
		self.check_permission("write")
		changed = []
		for mapping in self.ecommerce_item_group_mapping:
			names = frappe.get_all(
				"Style Attribute Variant", filters={"item_group": mapping.original_item_group}, pluck="name"
			)
			if not names:
				continue
			frappe.db.set_value(
				"Style Attribute Variant",
				{"item_group": mapping.original_item_group},
				"item_group",
				mapping.ecommerce_item_group,
			)
			changed += names
		# set_value fires no doc events: refresh cached pages and the search index here.
		if changed:
			bump_catalog()
			enqueue_upsert_many("Style Attribute Variant", changed)

	def onload(self):
		from commera.setup.demo.store import can_install_demo

		self.set_onload("can_install_demo", can_install_demo() and "System Manager" in frappe.get_roles())

	@frappe.whitelist(methods=["POST"])
	def install_demo_data(self):
		"""Seed the demo storefront in the company's own currency.
		Not install_demo_data: its price lists are hardcoded USD, which blocks every Sales Invoice on a non-USD company.
		"""
		self.check_permission("write")
		frappe.only_for("System Manager")
		from commera.setup.demo.store import (
			get_currency_profile,
			get_demo_company,
			install_store_demo,
			require_demo_site,
		)

		require_demo_site()

		# Refused here rather than in the job, so the merchant sees why nothing was seeded.
		get_currency_profile(frappe.db.get_value("Company", get_demo_company(), "default_currency"))

		frappe.enqueue(
			install_store_demo,
			queue="long",
			timeout=3000,
			enqueue_after_commit=True,
		)

		return "Demo data installation has been queued. This may take a few minutes. Check the background jobs for progress."

	@frappe.whitelist(methods=["POST"])
	def publish_all_items(self):
		"""Publish all items to website"""
		self.check_permission("write")
		frappe.only_for("System Manager")
		frappe.has_permission("Style Attribute Variant", "write", throw=True)
		from commera.setup.demo.publish import publish_all_demo_items

		frappe.enqueue(
			publish_all_demo_items,
			queue="default",
			timeout=600,
			enqueue_after_commit=True,
		)

		return "Publishing all items to website. This may take a moment. Refresh the page after completion."

	def generate_theme_css(self):
		"""Generate CSS custom properties from color scheme settings"""
		color = self.get_theme_colors()
		return f"""
		<style>
		:root {{
			--ls-primary: {color['primary_color']};
			--ls-primary-hover: {color['primary_hover_color']};
			--ls-link: {color['link_color']};
			--ls-link-hover: {color['link_hover_color']};
			--ls-accent: {color['accent_color']};
			--ls-border-accent: {color['border_accent_color']};
			--ls-button-bg: {color['button_bg_color']};
			--ls-strikethrough: {color['strikethrough_color']};
			--ls-badge-bg: {color['badge_bg_color']};
			--ls-heading-accent: {color['heading_accent_color']};
			--ls-brand-text: {color['brand_text_color']};
			--ls-secondary-accent: {color['secondary_accent_color']};
			--ls-form-accent: {color['form_accent_color']};
			--ls-focus-ring: {color['focus_ring_color']};
			--ls-carousel-dot: {color['accent_color']};
			--ls-footer-bg: {color['footer_bg_color']};
			--ls-footer-text: {color['footer_text_color']};
		}}

		/* Primary color utilities */
		.bg-primary {{ background-color: var(--ls-primary) !important; }}
		.text-primary {{ color: var(--ls-primary) !important; }}
		.border-primary {{ border-color: var(--ls-primary) !important; }}
		.hover\\:bg-primary-hover:hover {{ background-color: var(--ls-primary-hover) !important; }}
		.hover\\:text-primary-hover:hover {{ color: var(--ls-primary-hover) !important; }}
		.focus\\:border-primary:focus {{ border-color: var(--ls-primary) !important; }}

		/* Link color utilities */
		.text-link {{ color: var(--ls-link) !important; }}
		.hover\\:text-link-hover:hover {{ color: var(--ls-link-hover) !important; }}

		/* Accent color utilities */
		.bg-accent {{ background-color: var(--ls-accent) !important; }}
		.text-accent {{ color: var(--ls-accent) !important; }}
		.border-accent {{ border-color: var(--ls-border-accent) !important; }}
		.hover\\:bg-accent:hover {{ background-color: var(--ls-accent) !important; }}

		/* UI Element utilities */
		.bg-button {{ background-color: var(--ls-button-bg) !important; }}
		.text-strikethrough {{ color: var(--ls-strikethrough) !important; }}
		.bg-badge {{ background-color: var(--ls-badge-bg) !important; }}
		.text-heading-accent {{ color: var(--ls-heading-accent) !important; }}
		.text-brand {{ color: var(--ls-brand-text) !important; }}
		.text-secondary-accent {{ color: var(--ls-secondary-accent) !important; }}
		.bg-secondary-accent {{ background-color: var(--ls-secondary-accent) !important; }}
		.border-secondary-accent {{ border-color: var(--ls-secondary-accent) !important; }}
		.hover\\:bg-secondary-accent:hover {{ background-color: var(--ls-secondary-accent) !important; }}
		.accent-form {{ accent-color: var(--ls-form-accent) !important; }}
		.focus\\:ring-focus:focus {{ box-shadow: 0 0 0 2px var(--ls-focus-ring) !important; }}

		/* Footer utilities */
		.bg-footer {{ background-color: var(--ls-footer-bg) !important; }}
		.text-footer {{ color: var(--ls-footer-text) !important; }}
		</style>
		"""

	def get_theme_colors(self) -> dict[str, str]:
		"""Each theme color, or its default when the stored value is not a hex color."""
		return {
			fieldname: value if (value := self.get(fieldname)) and HEX_COLOR.match(value) else default
			for fieldname, default in THEME_COLOR_DEFAULTS.items()
		}


def generate_configurators_for_all_templates(attribute: str, log_name: str):
	item = frappe.qb.DocType("Item")
	configurator = frappe.qb.DocType("Style Attribute Configurator")

	query = (
		frappe.qb.from_(item)
		.left_join(configurator)
		.on(item.name == configurator.item_template)
		.select(item.name)
		.where(configurator.item_template.isnull() & item.has_variants)
	)
	results = query.run(as_dict=True)
	configurator_log = frappe.get_doc("Bulk Style Attribute Configurator Creation Log", log_name)
	configurator_log.configurators = []

	for row in results:
		item_name = row.get("name")
		configurator = frappe.get_doc(
			{
				"doctype": "Style Attribute Configurator",
				"item_template": item_name,
				"item_attribute": attribute,
			}
		).insert(ignore_permissions=True)
		variants_generated = configurator.get_total_variants()
		# nosemgrep: frappe-manual-commit  # job checkpoint, a crash keeps the configurators already made
		frappe.db.commit()
		configurator_log.append(
			"configurators",
			{
				"style_attribute_configurator": configurator.name,
				"variants_created": variants_generated,
			},
		)
		configurator_log.save()


def create_configurator_log():
	return frappe.get_doc(
		{
			"doctype": "Bulk Style Attribute Configurator Creation Log",
		}
	).insert(ignore_permissions=True)


def validate_no_market_url(default: str, codes: list[str]):
	"""A language en-AE would take /en-ae/, the URL of English in a market for the UAE."""
	for code in dict.fromkeys([default, *codes]):
		if market := find_market_by_prefix(code):
			frappe.throw(
				frappe._("Language {0} would take /{1}/, the URL of market {2}.").format(
					frappe.bold(code), code.lower(), frappe.bold(market)
				),
				title=frappe._("URL Taken"),
			)


def storefront_languages_changed(before, after) -> bool:
	def languages(doc):
		if doc is None:
			return None
		rows = [(row.language, row.published) for row in doc.get("storefront_languages") or []]
		return doc.get("default_storefront_language"), rows

	return languages(before) != languages(after)


def validate_price_list_currency(price_list: str, currency: str, label: str):
	price_list_currency = frappe.get_cached_value("Price List", price_list, "currency")
	if price_list_currency != currency:
		frappe.throw(
			frappe._(
				"{0} {1} is in {2}, but the store sells in {3}, the currency of its company. Pick a price list in {3}."
			).format(label, price_list, price_list_currency, currency)
		)


def validate_store_price_list(doc, method=None):
	if doc.is_new() or not doc.has_value_changed("currency"):
		return
	settings = frappe.get_cached_doc("Commera Settings")
	for fieldname in ("default_price_list", "sale_price_list"):
		if settings.get(fieldname) == doc.name and doc.currency != get_store_currency(settings.company):
			frappe.throw(
				frappe._("{0} is the {1} of the store, which sells in {2}.").format(
					doc.name, settings.meta.get_label(fieldname), get_store_currency(settings.company)
				)
			)
