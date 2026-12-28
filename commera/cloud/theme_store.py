import frappe
import requests
from frappe import _
from frappe.utils.caching import redis_cache
from frappe.utils.file_manager import save_file

from commera.marketplace import get_marketplace_url, get_theme_url, get_themes_url
from commera.shop_themes.theme_css import INPUT_CSS

CATALOG_TTL_SECONDS = 10 * 60
CATALOG_TIMEOUT_SECONDS = 5
DOWNLOAD_TIMEOUT_SECONDS = 30


def get_store_themes() -> list[dict]:
	themes_url = get_themes_url()
	if not themes_url:
		return []
	try:
		themes = fetch_catalog(themes_url)
	except (requests.RequestException, KeyError, ValueError):
		frappe.logger("commera").warning("Could not read the marketplace themes", exc_info=True)
		frappe.throw(_("Could not reach the Commera marketplace."))
	installed = {frappe.scrub(name) for name in frappe.get_all("Shop Theme", pluck="theme_name")}
	return [theme for theme in themes if frappe.scrub(theme["theme_name"]) not in installed]


@redis_cache(ttl=CATALOG_TTL_SECONDS)
def fetch_catalog(themes_url: str) -> list[dict]:
	response = requests.get(themes_url, timeout=CATALOG_TIMEOUT_SECONDS, allow_redirects=False)
	if response.status_code == 404:
		return []
	response.raise_for_status()
	return response.json()["themes"]


def install_store_theme(slug: str) -> str:
	theme_url = get_theme_url(slug)
	if not theme_url:
		frappe.throw(_("This site does not use the Commera marketplace"))
	try:
		bundle = fetch(theme_url).json()
		assets = download_assets(bundle)
	except (requests.RequestException, ValueError):
		frappe.log_error(title="Commera marketplace theme download failed", message=frappe.get_traceback())
		frappe.throw(_("Could not download the theme. Please try again."))

	theme = frappe.new_doc(
		"Shop Theme",
		theme_name=bundle["theme_name"],
		description=bundle.get("description"),
		theme_type="Sections",
		parent_theme=bundle["parent_theme"],
		marketplace_theme=slug,
		version=bundle.get("version"),
	)
	theme.flags.has_own_files = True
	theme.insert()
	add_theme_files(theme, bundle, assets)
	return theme.name


def fetch(url: str, timeout: int = DOWNLOAD_TIMEOUT_SECONDS) -> requests.Response:
	response = requests.get(url, timeout=timeout, allow_redirects=False)
	response.raise_for_status()
	return response


def download_assets(bundle: dict) -> dict[str, bytes]:
	marketplace_url = get_marketplace_url()
	urls = {file["url"] for file in bundle["files"] if file.get("url")}
	urls.update(bundle[field] for field in ("thumbnail", "thumbnail_dark") if bundle.get(field))
	for url in urls:
		if not url.startswith(f"{marketplace_url}/"):
			raise ValueError(f"{url} is not on {marketplace_url}")
	return {url: fetch(url).content for url in urls}


def add_theme_files(theme, bundle: dict, assets: dict[str, bytes]) -> None:
	file_urls = {}
	# Stylesheets go last, because they link to the fonts and images.
	for url, content in sorted(assets.items(), key=lambda asset: asset[0].endswith(".css")):
		if url.endswith(".css"):
			content = use_local_files(content.decode(), file_urls).encode()
		file = save_file(url.rsplit("/", 1)[-1], content, theme.doctype, theme.name, is_private=0)
		file_urls[url] = file.file_url
	# The Tailwind input goes last: with it in place, every saved file runs a CSS build.
	for file in sorted(bundle["files"], key=lambda file: file["path"] == INPUT_CSS):
		content = file.get("content")
		frappe.new_doc(
			"Shop Theme File",
			theme=theme.name,
			path=file["path"],
			content=content and use_local_files(content, file_urls),
			file=file_urls.get(file.get("url")),
		).insert()
	theme.db_set(
		{field: file_urls.get(bundle.get(field)) for field in ("thumbnail", "thumbnail_dark")}, notify=True
	)


def use_local_files(content: str, file_urls: dict[str, str]) -> str:
	for url, file_url in file_urls.items():
		content = content.replace(url, file_url)
	return content
