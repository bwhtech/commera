# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

"""Pure-Python inline SVG QR code generator for hosted gift card pages and headless views."""

from __future__ import annotations

from xml.sax.saxutils import escape

from frappe import _
from frappe.utils.data import cstr
from pyqrcode import create as create_qr_code

DEFAULT_QUIET_ZONE = 2
DEFAULT_SVG_SIZE = 180


def render_qr_svg(value: str, *, quiet_zone: int = DEFAULT_QUIET_ZONE, size: int = DEFAULT_SVG_SIZE) -> str:
	"""Render `value` as a self-contained inline SVG QR code without external JS or remote assets."""
	payload = cstr(value).strip()
	if not payload:
		return ""

	matrix = create_qr_code(payload, error="M").code
	dimension = len(matrix)
	border = max(int(quiet_zone), 0)
	total = dimension + (2 * border)
	path_commands = build_qr_path(matrix, border)
	aria_label = escape(_("Gift card QR code"))
	return (
		f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
		f'width="{size}" height="{size}" role="img" aria-label="{aria_label}" '
		f'shape-rendering="crispEdges">'
		f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
		f'<path fill="#111111" d="{path_commands}"/>'
		"</svg>"
	)


def build_qr_path(matrix: list[list[int]], border: int) -> str:
	"""Merge adjacent dark cells on each row into minimal SVG rectangles."""
	segments: list[str] = []
	for row_index, row in enumerate(matrix):
		y = row_index + border
		column = 0
		row_length = len(row)
		while column < row_length:
			if not row[column]:
				column += 1
				continue
			start = column
			while column < row_length and row[column]:
				column += 1
			run = column - start
			segments.append(f"M{start + border} {y}h{run}v1h-{run}z")
	return "".join(segments)
