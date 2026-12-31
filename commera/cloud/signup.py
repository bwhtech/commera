"""Links a self-hosted site: the merchant proves an email address, then Commera Cloud checks the hostname."""

import frappe
import requests
from frappe import _
from frappe.utils import validate_email_address

from commera.cloud import link
from commera.cloud.client import call_cloud
from commera.cloud.urls import (
	CONNECT_PATH,
	SEND_CODE_PATH,
	UNLINK_PATH,
	VERIFY_CODE_PATH,
	get_cloud_url,
)

CONNECT_TOKEN_CACHE_KEY = "commera_cloud_connect_token"
# A connect waits while Commera Cloud calls this site back, for up to 10 seconds.
TIMEOUT_SECONDS = 30


class CloudSignInError(frappe.ValidationError):
	"""The dashboard asks for a new email code. It strips only names that end in Error from a message."""


class CloudCodeError(frappe.ValidationError):
	"""The code is wrong, so the dashboard clears it. After any other refusal, the same code can work."""


def send_code(email: str) -> dict:
	email = validate_email_address(email.strip(), throw=True)
	return {"challenge": post(SEND_CODE_PATH, {"email": email})["challenge"]}


def verify_code(challenge: str, code: str) -> dict:
	"""The connect token stays on the server. The browser gets only what the next form shows."""
	account = post(VERIFY_CODE_PATH, {"challenge": challenge, "code": code.strip()})
	frappe.cache.set_value(
		get_connect_token_key(), account["connect_token"], expires_in_sec=account["expires_in"]
	)
	user = account["user"]
	return {
		"email": user["email"],
		"full_name": user["full_name"],
		"needs_profile": user["needs_profile"],
		"terms_version": user["terms_version"],
		"terms_url": user["terms_url"],
		"privacy_url": user["privacy_url"],
		"teams": [
			{"id": team["id"], "title": team["title"]}
			for team in account["teams"]
			if team["status"] != "suspended"
		],
	}


def connect_site(
	team_id: str | None = None,
	team_title: str | None = None,
	full_name: str | None = None,
	terms_version: str | None = None,
) -> None:
	"""`terms_version` is the version the merchant accepted, or None when they accepted it before."""
	connect_token = frappe.cache.get_value(get_connect_token_key(), expires=True)
	if not connect_token:
		throw_sign_in_expired()

	hostname = link.get_site_name()
	details = {
		"team_id": team_id,
		"team_title": team_title,
		"full_name": full_name,
		"accept_terms": bool(terms_version),
		"terms_version": terms_version,
	}
	result = post(
		CONNECT_PATH,
		{
			"hostname": hostname,
			**link.start_verification(),
			**{field: value for field, value in details.items() if value},
		},
		headers={"Authorization": f"Bearer {connect_token}"},
	)
	link.save_link(get_cloud_url(), result, hostname)
	frappe.cache.delete_value(get_connect_token_key())


def disconnect_site() -> None:
	if link.is_frappe_cloud_server():
		frappe.throw(_("Frappe Cloud connects this store on its own, so it cannot be disconnected here."))
	try:
		call_cloud(UNLINK_PATH)
	except requests.HTTPError as error:
		# Commera Cloud already dropped a key it answers 401 to.
		if error.response.status_code != 401:
			throw_refusal(error.response)
	except requests.RequestException:
		frappe.throw(_("Could not reach Commera Cloud."))
	link.clear_link()


def get_connect_token_key() -> str:
	return f"{CONNECT_TOKEN_CACHE_KEY}:{frappe.session.user}"


def post(path: str, data: dict, headers: dict | None = None) -> dict:
	cloud_url = get_cloud_url()
	if not cloud_url or frappe.get_single("Commera Cloud Settings").disabled:
		frappe.throw(_("This site does not use Commera Cloud"))
	try:
		response = requests.post(
			f"{cloud_url}{path}", json=data, headers=headers, timeout=TIMEOUT_SECONDS, allow_redirects=False
		)
	except requests.RequestException:
		frappe.throw(_("Could not reach Commera Cloud."))
	if not response.ok:
		throw_refusal(response)
	return response.json()


def throw_refusal(response: requests.Response) -> None:
	refusal = read_refusal(response)
	if refusal.get("code") == "unauthenticated":
		throw_sign_in_expired()
	message = get_refusal_messages().get(refusal.get("code")) or refusal.get("detail")
	exception = CloudCodeError if refusal.get("code") == "invalid_credentials" else frappe.ValidationError
	frappe.throw(message or _("Commera Cloud could not do this now. Try again later."), exception)


def read_refusal(response: requests.Response) -> dict:
	try:
		refusal = response.json()
	except ValueError:
		return {}
	return refusal if isinstance(refusal, dict) else {}


def throw_sign_in_expired() -> None:
	frappe.throw(_("Your sign-in expired. Get a new code to continue."), CloudSignInError)


def get_refusal_messages() -> dict[str, str]:
	"""Commera Cloud answers in English. A code without a message here shows its own detail."""
	return {
		"invalid_credentials": _("This code is wrong or has expired."),
		"rate_limited": _("Too many tries. Wait a minute, then try again."),
		"verification_failed": _(
			"Commera Cloud could not open {0}. Check that your store is public and uses HTTPS, then try again."
		).format(link.get_site_name()),
		"hostname_conflict": _(
			"Another Commera Cloud account already uses this store's address. Contact support to move it."
		),
		"pending_team_limit": _(
			"You already have a business that waits for approval. Choose that one instead."
		),
		"pending_site_limit": _("This business can connect one store until we approve it."),
		"site_disabled": _("Commera Cloud turned off this store. Contact support."),
		"team_suspended": _("Commera Cloud suspended this business. Contact support."),
	}
