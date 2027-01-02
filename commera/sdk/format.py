import os
from contextlib import suppress
from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.utils.data import cint, cstr, sha256_hash
from PIL import Image, ImageOps
from redis.exceptions import LockError

from commera.localization import switch_url, url
from commera.localization.formatter import Formatter
from commera.shop_themes.doctype.shop_theme.shop_theme import is_within_directory

__all__ = [
	"IMAGE_WIDTHS",
	"date",
	"image_url",
	"money",
	"money_html",
	"number",
	"product_url",
	"signed_money_html",
	"switch_url",
	"url",
]

IMAGE_WIDTHS = (160, 320, 480, 640, 960, 1280, 1920)
RESIZED_IMAGES_URL = "/files/commera-images"
RESIZABLE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
RESIZE_ENDPOINT = "/api/v2/method/commera.api.storefront.images.get_resized_image"
WEBP_QUALITY = 80
MAX_SOURCE_IMAGE_BYTES = 25 * 1024 * 1024
MAX_SOURCE_IMAGE_PIXELS = 25_000_000
RESIZE_LOCK_SECONDS = 30
RESIZE_WAIT_SECONDS = 10
RESIZE_RETRY_AFTER_SECONDS = 5


class ImageResizeBusy(Exception):
	"""Another request is resizing this target image."""

	http_status_code = 503


def money(amount: float | None, currency: str | None = None) -> str:
	"""Plain Unicode text for SDK and API responses."""
	return Formatter.current().money_text(amount, currency)


def isolate_left_to_right(text: str | None) -> str:
	"""Keeps a left-to-right value, such as a phone number, in order inside right-to-left copy."""
	return f"\u2066{text}\u2069"


def money_html(amount: float | None, currency: str | None = None, precision: int | None = None) -> str:
	"""Escaped presentation HTML for templates, including the sign screen-reader label."""
	return Formatter.current().money(amount, currency, precision=precision)


def signed_money_html(amount, currency=None, minus="\u2212") -> str:
	return Formatter.current().signed_money(amount, currency, minus)


def number(value: float | None, precision: int = 0) -> str:
	return Formatter.current().number(value, precision)


def date(value, style: str = "medium") -> str:
	"""`style` is short, medium, long or full, in the current language."""
	return Formatter.current().date(value, style)


def product_url(handle: str) -> str:
	if not handle:
		frappe.throw(_("A product URL needs the product's handle."))
	return url(f"/products/{quote(cstr(handle))}")


def image_url(path: str | None, width: int | None = None) -> str | None:
	if not width or not is_resizable(path):
		return path or None
	width = get_image_width(width)
	resized_url = get_resized_image_url(path, width)
	if os.path.isfile(get_public_path(resized_url)):
		return resized_url
	return f"{RESIZE_ENDPOINT}?{urlencode({'path': path, 'width': width})}"


def save_resized_image(path: str, width: int) -> str:
	if not is_resizable(path) or width not in IMAGE_WIDTHS:
		frappe.throw(
			_("Only public JPEG, PNG and WebP files resize, to one of {0} pixels wide.").format(
				", ".join(str(allowed) for allowed in IMAGE_WIDTHS)
			)
		)
	source = get_public_path(path)
	if not is_within_directory(frappe.get_site_path("public", "files"), source) or not os.path.isfile(source):
		frappe.throw(_("Image {0} not found").format(path), frappe.DoesNotExistError)

	resized_url = get_resized_image_url(path, width)
	target = get_public_path(resized_url)
	if os.path.isfile(target):
		return resized_url
	if os.path.getsize(source) > MAX_SOURCE_IMAGE_BYTES:
		frappe.throw(_("Image exceeds the maximum size for resizing."))

	lock_key = frappe.cache.make_key(f"commera:resize:{width}:{sha256_hash(path)[:24]}")
	lock = frappe.cache.lock(lock_key, timeout=RESIZE_LOCK_SECONDS)
	if not lock.acquire(blocking=True, blocking_timeout=RESIZE_WAIT_SECONDS):
		if os.path.isfile(target):
			return resized_url
		raise ImageResizeBusy
	try:
		if os.path.isfile(target):
			return resized_url
		resize_source_image(source, path, target, width)
		return resized_url
	finally:
		with suppress(LockError):
			lock.release()


def resize_source_image(source: str, path: str, target: str, width: int):
	try:
		with Image.open(source) as opened:
			if opened.width * opened.height > MAX_SOURCE_IMAGE_PIXELS:
				frappe.throw(_("Image exceeds the maximum dimensions for resizing."))
			image = ImageOps.exif_transpose(opened)
			image = image.convert("RGBA" if image.has_transparency_data else "RGB")
			image.thumbnail((width, image.height), Image.Resampling.LANCZOS)
			os.makedirs(os.path.dirname(target), exist_ok=True)
			partial_target = f"{target}.{frappe.generate_hash(length=8)}.part"
			try:
				image.save(partial_target, format="WEBP", quality=WEBP_QUALITY)
				os.replace(partial_target, target)
			except Exception:
				with suppress(OSError):
					os.remove(partial_target)
				raise
	except Image.DecompressionBombError:
		frappe.throw(_("Image exceeds the maximum dimensions for resizing."))
	except OSError:
		frappe.throw(_("Unable to read file format for {0}").format(path))


def is_resizable(path: str | None) -> bool:
	path = cstr(path)
	return (
		path.startswith("/files/")
		and not path.startswith(f"{RESIZED_IMAGES_URL}/")
		and path.lower().endswith(RESIZABLE_EXTENSIONS)
	)


def get_image_width(width: int) -> int:
	return next((allowed for allowed in IMAGE_WIDTHS if allowed >= cint(width)), IMAGE_WIDTHS[-1])


def get_resized_image_url(path: str, width: int) -> str:
	return f"{RESIZED_IMAGES_URL}/{width}/{sha256_hash(path)[:24]}.webp"


def get_public_path(url: str) -> str:
	return frappe.get_site_path("public", url.lstrip("/"))
