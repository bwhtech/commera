from frappe import _
from werkzeug.wrappers import Response

from commera.markdown_pages.negotiation import MarkdownRoute, get_markdown_route, supports_markdown
from commera.markdown_pages.pages import PAGES

CONTENT_TYPE = "text/markdown; charset=utf-8"


class MarkdownPageRenderer:
	"""page_renderer: the Markdown version of a storefront page. It runs after the private-store
	gate, which hides it as it hides the HTML."""

	def __init__(self, path, http_status_code=None):
		self.path = path
		self.route = get_markdown_route()

	def can_render(self):
		return self.route is not None

	def render(self):
		page = PAGES[self.route.kind](self.route)
		# A `.md` listing with a legacy grid control is a 404, never HTML cached under the page's key.
		body = page.render() if supports_markdown(self.route) else None
		if body is None:
			return markdown_response(f"# {_('Page not found')}\n", 404)
		response = markdown_response(body, 200, self.route)
		if page.noindex:
			response.headers["X-Robots-Tag"] = "noindex"
		return response


def markdown_response(body: str, status: int, route: MarkdownRoute | None = None) -> Response:
	headers = {"Vary": "Accept"}
	if route:
		headers["Link"] = f'<{route.html_url()}>; rel="canonical"'
	else:
		headers["Cache-Control"] = "no-store"
	return Response(body, status=status, content_type=CONTENT_TYPE, headers=headers)
