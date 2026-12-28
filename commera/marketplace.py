"""Every link to the Commera marketplace. Change an address here and nowhere else."""

from urllib.parse import quote

import frappe

MARKETPLACE_URL = "https://cloud.commera.app"
# Set this in the site config to use another marketplace, or to "" to use none.
MARKETPLACE_URL_CONFIG_KEY = "commera_marketplace_url"
THEMES_PATH = "/v1/themes"


def get_marketplace_url() -> str:
	configured_url = frappe.conf.get(MARKETPLACE_URL_CONFIG_KEY)
	return (MARKETPLACE_URL if configured_url is None else configured_url).rstrip("/")


def get_themes_url() -> str:
	marketplace_url = get_marketplace_url()
	return marketplace_url and marketplace_url + THEMES_PATH


def get_theme_url(slug: str) -> str:
	themes_url = get_themes_url()
	return themes_url and f"{themes_url}/{quote(slug, safe='')}"
