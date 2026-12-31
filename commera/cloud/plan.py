"""The plan of a linked site, its limits, and what it used this month."""

import frappe
import requests
from frappe import _

from commera.cloud.client import read_cloud
from commera.cloud.signup import read_refusal
from commera.cloud.urls import BILLING_PATH, SITE_PATH

# Each service that Commera shows, and the entitlement field that holds its monthly limit.
SERVICE_LIMIT_FIELDS = {
	"push": "monthly_sends",
	"whatsapp_shared": "monthly_messages",
	"whatsapp_own": "monthly_messages",
}
REFUSED_ACCESS = ("site_disabled", "team_suspended", "team_rejected")


def get_plan() -> dict:
	"""`access` is "active", "pending", a REFUSED_ACCESS code, or "refused" for a key that no longer works."""
	try:
		site = read_cloud(SITE_PATH)
		billing = read_cloud(BILLING_PATH)
	except requests.HTTPError as error:
		access = get_refused_access(error.response)
		if not access:
			frappe.throw(_("Commera Cloud could not do this now. Try again later."))
		return {"access": access}
	except requests.RequestException:
		frappe.throw(_("Could not reach Commera Cloud."))

	return {
		"access": site["team_status"],
		"name": billing["plan"]["name"],
		"is_free": billing["plan"]["status"] == "free",
		"services": get_used_services(billing["usage"]),
		"resets_on": billing["usage_reset_at"][:10],
		"higher_plans": get_higher_plans(billing),
	}


def get_refused_access(response: requests.Response) -> str | None:
	if response.status_code == 401:
		return "refused"
	code = read_refusal(response).get("code")
	return code if code in REFUSED_ACCESS else None


def get_used_services(usage: list[dict]) -> list[dict]:
	return [
		{"service": row["service"], "used": row["used"], "monthly_limit": row["monthly_limit"]}
		for row in usage
		if row["enabled"] and row["service"] in SERVICE_LIMIT_FIELDS
	]


def get_higher_plans(billing: dict) -> list[dict]:
	"""Prices stay out until Commera Cloud sells these plans."""
	plans = billing["available_plans"]
	codes = [plan["code"] for plan in plans]
	current = billing["plan"]["code"]
	# Commera Cloud lists the plans from the lowest to the highest.
	higher = plans[codes.index(current) + 1 :] if current in codes else []
	return [
		{"code": plan["code"], "name": plan["name"], "services": get_plan_services(plan["entitlements"])}
		for plan in higher
	]


def get_plan_services(entitlements: dict) -> list[dict]:
	return [
		{"service": service, "monthly_limit": entitlements[service][limit_field]}
		for service, limit_field in SERVICE_LIMIT_FIELDS.items()
		if entitlements[service]["enabled"]
	]
