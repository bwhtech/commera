# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""What staff may put on a public file address, where anyone can open it on the store's own domain."""

import os
import re

import filetype
import frappe
from frappe import _
from lxml import etree

from commera.platform.roles import is_store_staff_only

PHOTO_EXTENSIONS = frozenset(
	".jpg .jpeg .jfif .png .apng .webp .gif .avif .heic .heif .bmp .ico .tif .tiff".split()
)
VIDEO_EXTENSIONS = frozenset(".mp4 .m4v .webm .mov .ogv .ogg".split())
# A browser opens these as a page, and runs the scripts in them.
PAGE_EXTENSIONS = frozenset(
	".html .htm .xhtml .xht .shtml .shtm .mhtml .mht .xml .xsl .xslt .svgz .swf".split()
)

SVG_NAMESPACE = "http://www.w3.org/2000/svg"
XHTML_NAMESPACE = "http://www.w3.org/1999/xhtml"
SVG_SCRIPT_TAGS = frozenset(("script", "handler", "listener"))
# Design tools put plain text and blur effects in these, inside a foreignObject.
SVG_XHTML_TAGS = frozenset(("div", "span", "p", "br", "b", "strong", "i", "em", "u"))
SAFE_LINK = re.compile(r"(https?:|mailto:|tel:|data:image/(?!svg)|[^:]*$|[^:]*[/?#])", re.IGNORECASE)


def validate_image(file_name: str, content: bytes) -> None:
	extension = get_extension(file_name)
	if extension == ".svg":
		return validate_svg(file_name, content)
	is_photo = (filetype.guess_mime(content) or "").startswith("image/")
	if not is_photo or extension not in ("", *PHOTO_EXTENSIONS):
		frappe.throw(_("{0} is not an image").format(frappe.bold(file_name)))


def validate_media(file_name: str, content: bytes) -> None:
	if get_extension(file_name) not in VIDEO_EXTENSIONS:
		validate_image(file_name, content)


def validate_not_a_page(file_name: str, content: bytes) -> None:
	extension = get_extension(file_name)
	if extension == ".svg":
		validate_svg(file_name, content)
	elif extension in PAGE_EXTENSIONS:
		frappe.throw(
			_("{0} is a web page, so it can only be uploaded as a private file").format(
				frappe.bold(file_name)
			)
		)


def validate_staff_file(doc, method: str | None = None) -> None:
	"""The plain Frappe upload takes any public file, so store staff without full access are checked here."""
	if doc.is_private or doc.is_folder or doc.is_remote_file or doc.flags.copy_from_existing_file:
		return
	if get_extension(doc.file_url) not in (".svg", *PAGE_EXTENSIONS) or not is_store_staff_only():
		return
	validate_not_a_page(doc.file_url, doc.get_content(encodings=[]))


def get_extension(file_name: str | None) -> str:
	return os.path.splitext((file_name or "").strip())[1].lower()


def validate_svg(file_name: str, content: bytes) -> None:
	parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
	try:
		root = etree.fromstring(content, parser)
	except (etree.XMLSyntaxError, ValueError):
		root = None
	if root is None or root.tag != f"{{{SVG_NAMESPACE}}}svg":
		frappe.throw(_("{0} is not an image").format(frappe.bold(file_name)))
	if can_run_code(root):
		frappe.throw(
			_("{0} contains code. Export it again as a plain SVG, or use a PNG.").format(
				frappe.bold(file_name)
			)
		)


def can_run_code(svg) -> bool:
	document = svg.getroottree()
	document_type = document.docinfo.internalDTD
	if document_type is not None and any(document_type.iterentities()):
		return True
	if document.xpath("//processing-instruction('xml-stylesheet')"):
		return True
	return any(is_code_element(element) for element in svg.iter("*"))


def is_code_element(element) -> bool:
	name = etree.QName(element)
	if name.namespace == XHTML_NAMESPACE and name.localname not in SVG_XHTML_TAGS:
		return True
	if name.localname.lower() in SVG_SCRIPT_TAGS:
		return True
	return any(is_code_attribute(etree.QName(key), value) for key, value in element.attrib.items())


def is_code_attribute(name, value: str) -> bool:
	attribute = name.localname.lower()
	# Browsers skip spaces and control characters in a link's scheme.
	value = re.sub(r"[\x00-\x20]+", "", value)
	if attribute == "href":
		return not SAFE_LINK.match(value)
	if attribute == "attributename":
		return value.lower().startswith("on") or value.lower().endswith("href")
	return not name.namespace and attribute.startswith("on")
