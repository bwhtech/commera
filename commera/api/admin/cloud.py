import frappe
import requests
from frappe import _

from commera.cloud import link, plan, signup
from commera.cloud.client import is_linked
from commera.cloud.urls import get_cloud_url
from commera.platform.roles import is_commera_admin

SETTINGS_DOCTYPE = "Commera Cloud Settings"


@frappe.whitelist(methods=["GET"])
def get_connection() -> dict:
	"""How this store is linked to Commera Cloud. It makes no request to Commera Cloud."""
	require_admin()
	settings = frappe.get_single(SETTINGS_DOCTYPE)
	return {
		"status": get_status(settings),
		"on_frappe_cloud": link.is_frappe_cloud_server(),
		"can_manage": bool(frappe.has_permission(SETTINGS_DOCTYPE, "write")),
		"hostname": link.get_site_name(),
		"linked_site": settings.site,
		"team": settings.team,
		"user": get_suggested_user(),
	}


@frappe.whitelist(methods=["GET"])
def get_plan() -> dict:
	require_admin()
	return plan.get_plan()


@frappe.whitelist(methods=["POST"])
def send_code(email: str) -> dict:
	require_manager()
	return signup.send_code(email)


@frappe.whitelist(methods=["POST"])
def verify_code(challenge: str, code: str) -> dict:
	require_manager()
	return signup.verify_code(challenge, code)


@frappe.whitelist(methods=["POST"])
def connect_store(
	team_id: str | None = None,
	team_title: str | None = None,
	full_name: str | None = None,
	terms_version: str | None = None,
) -> None:
	require_manager()
	signup.connect_site(team_id, team_title, full_name, terms_version)


@frappe.whitelist(methods=["POST"])
def connect_frappe_cloud_store() -> None:
	"""Frappe Cloud stores connect in the background. This tries again at once."""
	try:
		link.link_site_now()
	except requests.RequestException:
		frappe.log_error(title="Commera Cloud link failed")
		frappe.throw(_("Could not reach Commera Cloud."))


@frappe.whitelist(methods=["POST"])
def disconnect_store() -> None:
	require_manager()
	signup.disconnect_site()


def require_admin() -> None:
	if not is_commera_admin():
		frappe.throw(_("Only a Commera Admin can see Commera Cloud."), frappe.PermissionError)


def require_manager() -> None:
	frappe.has_permission(SETTINGS_DOCTYPE, "write", throw=True)


def get_status(settings) -> str:
	if settings.disabled or not get_cloud_url():
		return "off"
	return "connected" if is_linked() else "not_connected"


def get_suggested_user() -> dict:
	"""Administrator and Guest have a placeholder name and email."""
	if frappe.session.user in frappe.STANDARD_USERS:
		return {"email": "", "full_name": ""}
	return frappe.db.get_value("User", frappe.session.user, ["email", "full_name"], as_dict=True)
