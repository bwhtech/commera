"""JSON-RPC errors for /mcp/public bodies that Frappe rejects before its before_request hooks run."""

import frappe
import orjson
from werkzeug.exceptions import HTTPException
from werkzeug.wrappers import Request, Response

from commera.public_mcp import MCP_PATH


def recover_body_error(response: Response, request: Request):
	"""after_request hook: frappe.app.make_form_dict answers 417 to a body that is not a JSON object.
	For /mcp/public, finish init_request here, so the MCP server answers with a JSON-RPC error."""
	if not is_rejected_mcp_body(response, request):
		return
	if replacement := finish_init_request(request):
		response.status_code = replacement.status_code
		response.headers.clear()
		response.headers.extend(replacement.headers)
		response.set_data(replacement.get_data())


def is_rejected_mcp_body(response: Response, request: Request) -> bool:
	# No http_request: init_request stopped in make_form_dict, before the session loaded.
	return (
		response.status_code == 417
		and not getattr(frappe.local, "http_request", None)
		and request.path.rstrip("/").endswith(MCP_PATH)
		and request.is_json
		and not is_json_container(request.get_data())
	)


def finish_init_request(request: Request) -> Response | None:
	"""The steps of frappe.app.init_request after make_form_dict: the session and CSRF checks, then the
	before_request hooks. serve_agent_request raises the MCP response; other paths keep Frappe's."""
	from frappe.app import handle_exception
	from frappe.auth import HTTPRequest

	frappe.local.form_dict = frappe._dict()
	try:
		frappe.local.http_request = HTTPRequest()
		for before_request_task in frappe.get_hooks("before_request"):
			frappe.get_attr(before_request_task)()
	except HTTPException as error:
		return error.get_response(request.environ)
	except Exception as error:
		return handle_exception(error)
	return None


def is_json_container(body: bytes) -> bool:
	"""Parsed with orjson, as make_form_dict and the MCP transport parse it."""
	try:
		return isinstance(orjson.loads(body), dict | list)
	except orjson.JSONDecodeError:
		return False
