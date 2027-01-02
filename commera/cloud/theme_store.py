import time
from pathlib import PurePosixPath
from urllib.parse import urlparse

import frappe
import requests
from frappe import _
from frappe.utils.caching import redis_cache
from frappe.utils.file_manager import save_file
from frappe.utils.html_utils import sanitize_svg

from commera.cloud.urls import get_cloud_url, get_theme_url, get_themes_url
from commera.shop_themes.doctype.shop_theme_file.shop_theme_file import ASSET_PATH
from commera.shop_themes.theme_css import INPUT_CSS

CATALOG_TTL_SECONDS = 10 * 60
CATALOG_TIMEOUT_SECONDS = 5
DOWNLOAD_TIMEOUT_SECONDS = 30
INSTALL_LOCK_SECONDS = 3 * 60
MAX_CATALOG_BYTES = 2 * 1024 * 1024
MAX_BUNDLE_BYTES = 5 * 1024 * 1024
MAX_BUNDLE_FILES = 200
MAX_ASSET_FILES = 100
MAX_ASSET_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_INSTALL_SECONDS = 60
DOWNLOAD_CHUNK_SIZE = 64 * 1024

ALLOWED_JSON_MIME_TYPES = frozenset({"application/json"})
ALLOWED_ASSET_MIME_TYPES = {
	".css": frozenset({"text/css"}),
	".webp": frozenset({"image/webp"}),
	".png": frozenset({"image/png"}),
	".jpg": frozenset({"image/jpeg"}),
	".jpeg": frozenset({"image/jpeg"}),
	".gif": frozenset({"image/gif"}),
	".avif": frozenset({"image/avif"}),
	".svg": frozenset({"image/svg+xml"}),
	".woff": frozenset({"font/woff", "application/font-woff", "application/octet-stream"}),
	".woff2": frozenset({"font/woff2", "application/font-woff2", "application/octet-stream"}),
}
ALLOWED_THUMBNAIL_EXTENSIONS = frozenset({".webp", ".png", ".jpg", ".jpeg", ".gif", ".avif", ".svg"})


def get_store_themes() -> list[dict]:
	themes_url = get_themes_url()
	if not themes_url:
		return []
	try:
		themes = fetch_catalog(themes_url)
	except (requests.RequestException, KeyError, ValueError):
		frappe.logger("commera").warning("Could not read the marketplace themes", exc_info=True)
		frappe.throw(_("Could not reach Commera Cloud."))
	installed = {frappe.scrub(name): name for name in frappe.get_all("Shop Theme", pluck="name")}
	store_themes = []
	for theme in themes:
		installed_theme = installed.get(frappe.scrub(theme["theme_name"]))
		installing = not installed_theme and bool(frappe.cache.exists(get_install_key(theme["name"])))
		store_themes.append({**theme, "installed_theme": installed_theme, "installing": installing})
	return store_themes


def get_install_key(slug: str) -> str:
	return f"commera_theme_install:{slug}"


def lock_install(slug: str) -> None:
	key = frappe.cache.make_key(get_install_key(slug))
	if not frappe.cache.lock(key, timeout=INSTALL_LOCK_SECONDS).acquire(blocking=False):
		frappe.throw(_("This theme is already being installed."))
	frappe.db.after_commit.add(lambda: frappe.cache.expire(key, 2))
	frappe.db.after_rollback.add(lambda: frappe.cache.delete(key))


@redis_cache(ttl=CATALOG_TTL_SECONDS)
def fetch_catalog(themes_url: str) -> list[dict]:
	deadline = time.monotonic() + CATALOG_TIMEOUT_SECONDS
	try:
		payload = fetch_bytes(
			themes_url, MAX_CATALOG_BYTES, deadline, ALLOWED_JSON_MIME_TYPES, timeout=CATALOG_TIMEOUT_SECONDS
		)
	except requests.HTTPError as error:
		if error.response is not None and error.response.status_code == 404:
			return []
		raise
	data = frappe.parse_json(payload.decode("utf-8"))
	if not isinstance(data, dict) or not isinstance(data.get("themes"), list):
		raise ValueError("Invalid marketplace theme catalog")
	return data["themes"]


def install_store_theme(slug: str) -> str:
	theme_url = get_theme_url(slug)
	if not theme_url:
		frappe.throw(_("This site does not use Commera Cloud"))
	if installed_theme := frappe.db.exists("Shop Theme", {"marketplace_theme": slug}):
		return installed_theme
	lock_install(slug)
	try:
		deadline = time.monotonic() + MAX_INSTALL_SECONDS
		bundle_limit = min(MAX_BUNDLE_BYTES, MAX_TOTAL_BYTES)
		bundle_bytes = fetch_bytes(theme_url, bundle_limit, deadline, ALLOWED_JSON_MIME_TYPES)
		bundle = frappe.parse_json(bundle_bytes.decode("utf-8"))
		if not isinstance(bundle, dict):
			raise ValueError("Invalid marketplace theme bundle")
		assets = download_assets(bundle, slug, MAX_TOTAL_BYTES - len(bundle_bytes), deadline)
	except (requests.RequestException, KeyError, TypeError, ValueError):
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


def fetch_bytes(
	url: str,
	max_bytes: int,
	deadline: float,
	allowed_mime_types: frozenset[str] | None = None,
	timeout: int = DOWNLOAD_TIMEOUT_SECONDS,
) -> bytes:
	if max_bytes <= 0:
		raise ValueError("Download size limit exceeded")
	remaining = deadline - time.monotonic()
	if remaining <= 0:
		raise ValueError("Theme download timed out")

	response = requests.get(url, timeout=min(timeout, remaining), allow_redirects=False, stream=True)
	try:
		response.raise_for_status()
		check_response_headers(response, max_bytes, allowed_mime_types)
		return read_response_chunks(response, max_bytes, deadline)
	finally:
		if getattr(response, "raw", None) is not None:
			response.close()


def check_response_headers(
	response: requests.Response, max_bytes: int, allowed_mime_types: frozenset[str] | None
) -> None:
	content_type = (response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
	if allowed_mime_types and content_type and content_type not in allowed_mime_types:
		raise ValueError(f"Unsupported content type: {content_type}")

	content_length = response.headers.get("Content-Length")
	if content_length is not None:
		try:
			declared_size = int(content_length)
		except ValueError as error:
			raise ValueError("Invalid Content-Length header") from error
		if declared_size < 0 or declared_size > max_bytes:
			raise ValueError(f"Response size {declared_size} exceeds limit {max_bytes}")


def read_response_chunks(response: requests.Response, max_bytes: int, deadline: float) -> bytes:
	if getattr(response, "raw", None) is not None:
		chunks = response.iter_content(chunk_size=DOWNLOAD_CHUNK_SIZE)
	else:
		raw_bytes = response.content
		chunks = (
			raw_bytes[offset : offset + DOWNLOAD_CHUNK_SIZE]
			for offset in range(0, len(raw_bytes), DOWNLOAD_CHUNK_SIZE)
		)

	data = bytearray()
	for chunk in chunks:
		if not chunk:
			continue
		if time.monotonic() > deadline:
			raise ValueError("Theme download timed out")
		data.extend(chunk)
		if len(data) > max_bytes:
			raise ValueError(f"Response exceeds size limit {max_bytes}")
	return bytes(data)


def canonical_extension(extension: str) -> str:
	return ".jpg" if extension == ".jpeg" else extension


def is_on_cloud_origin(url: str, cloud_url: str) -> bool:
	parsed = urlparse(url)
	cloud = urlparse(cloud_url)
	base_path = f"{cloud.path.rstrip('/')}/"
	return (
		parsed.scheme == cloud.scheme
		and parsed.netloc == cloud.netloc
		and parsed.path.startswith(base_path)
		and ".." not in parsed.path.split("/")
	)


def get_url_extension(url: str) -> str:
	return PurePosixPath(urlparse(url).path).suffix.lower()


def collect_asset_specs(bundle: dict, slug: str) -> dict[str, tuple[str, str]]:
	cloud_url = get_cloud_url()
	files = bundle.get("files")
	if not isinstance(files, list) or len(files) > MAX_BUNDLE_FILES:
		raise ValueError("Theme bundle has too many files")

	specs: dict[str, tuple[str, str]] = {}
	for entry in files:
		if not isinstance(entry, dict) or not entry.get("path"):
			raise ValueError("Invalid theme file entry")
		url = entry.get("url")
		if not url:
			continue
		if not isinstance(url, str) or not is_on_cloud_origin(url, cloud_url):
			raise ValueError(f"{url} is not on {cloud_url}")
		if not ASSET_PATH.match(entry["path"]):
			raise ValueError(f"{entry['path']} is not an allowed theme asset path")
		path_extension = PurePosixPath(entry["path"]).suffix.lower()
		url_extension = get_url_extension(url)
		if url_extension not in ALLOWED_ASSET_MIME_TYPES or canonical_extension(
			url_extension
		) != canonical_extension(path_extension):
			raise ValueError(f"Asset URL extension does not match {entry['path']}")
		specs.setdefault(url, (PurePosixPath(entry["path"]).name, path_extension))

	for field in ("thumbnail", "thumbnail_dark"):
		url = bundle.get(field)
		if not url:
			continue
		if not isinstance(url, str) or not is_on_cloud_origin(url, cloud_url):
			raise ValueError(f"{url} is not on {cloud_url}")
		url_extension = get_url_extension(url)
		if url_extension not in ALLOWED_THUMBNAIL_EXTENSIONS:
			raise ValueError(f"Unsupported thumbnail extension: {url_extension}")
		if url in specs and specs[url][1] not in ALLOWED_THUMBNAIL_EXTENSIONS:
			raise ValueError(f"Unsupported thumbnail extension: {specs[url][1]}")
		specs.setdefault(
			url, (f"{frappe.scrub(slug)}-{field.replace('_', '-')}{url_extension}", url_extension)
		)

	if len(specs) > MAX_ASSET_FILES:
		raise ValueError("Theme bundle has too many assets")
	return specs


def download_assets(
	bundle: dict, slug: str, remaining_bytes: int, deadline: float
) -> dict[str, tuple[str, bytes]]:
	specs = collect_asset_specs(bundle, slug)
	assets: dict[str, tuple[str, bytes]] = {}
	for url, (filename, extension) in specs.items():
		per_file_limit = min(MAX_ASSET_BYTES, remaining_bytes)
		content = fetch_bytes(url, per_file_limit, deadline, ALLOWED_ASSET_MIME_TYPES[extension])
		remaining_bytes -= len(content)
		if extension == ".svg":
			content = sanitize_svg(content.decode("utf-8")).encode("utf-8")
		assets[url] = (filename, content)
	return assets


def add_theme_files(theme, bundle: dict, assets: dict[str, tuple[str, bytes]]) -> None:
	file_urls = {}
	# Stylesheets go last, because they link to the fonts and images.
	for url, (filename, content) in sorted(assets.items(), key=lambda asset: asset[1][0].endswith(".css")):
		if filename.endswith(".css"):
			content = use_local_files(content.decode("utf-8"), file_urls).encode("utf-8")
		file = save_file(filename, content, theme.doctype, theme.name, is_private=0)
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
