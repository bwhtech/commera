"""Every Commera Cloud address. Change one here and nowhere else."""

from urllib.parse import quote

import frappe

CLOUD_URL = "https://cloud.commera.app"
# Set this in the site config to use another Commera Cloud, or to "" to use none.
CLOUD_URL_CONFIG_KEY = "commera_cloud_url"
LINK_PATH = "/v1/auth/frappe-cloud/exchange"
SEND_CODE_PATH = "/v1/auth/self-hosted/code"
VERIFY_CODE_PATH = "/v1/auth/self-hosted/verify"
CONNECT_PATH = "/v1/auth/self-hosted/connect"
SITE_PATH = "/v1/site"
UNLINK_PATH = "/v1/site/unlink"
BILLING_PATH = "/v1/site/billing"
PUSH_PATH = "/v1/push/send"
THEMES_PATH = "/v1/themes"


def get_cloud_url() -> str:
	configured_url = frappe.conf.get(CLOUD_URL_CONFIG_KEY)
	return (CLOUD_URL if configured_url is None else configured_url).rstrip("/")


def get_themes_url() -> str:
	cloud_url = get_cloud_url()
	return cloud_url and cloud_url + THEMES_PATH


def get_theme_url(slug: str) -> str:
	themes_url = get_themes_url()
	return themes_url and f"{themes_url}/{quote(slug, safe='')}"
