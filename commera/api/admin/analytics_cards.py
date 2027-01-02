"""The Desk Number Cards for Facebook and GA4 (System Manager only)."""

import frappe
from frappe.utils.data import cint

from commera.analytics import facebook, ga4


@frappe.whitelist()
def get_facebook_summary():
	frappe.only_for("System Manager")
	return facebook.get_summary()


def event_card(event):
	frappe.only_for("System Manager")
	# broken credentials must degrade to 0, not error-spam the Desk dashboard
	try:
		totals = facebook.get_summary()["totals"]
	except Exception as error:
		frappe.logger("commera").warning("Facebook analytics card %s failed: %s", event, error)
		totals = {}
	return {"value": cint(totals.get(event)), "fieldtype": "Int"}


@frappe.whitelist()
def pageview_count(filters: dict | list | str | None = None):
	return event_card("PageView")


@frappe.whitelist()
def viewcontent_count(filters: dict | list | str | None = None):
	return event_card("ViewContent")


@frappe.whitelist()
def addtocart_count(filters: dict | list | str | None = None):
	return event_card("AddToCart")


@frappe.whitelist()
def initiatecheckout_count(filters: dict | list | str | None = None):
	return event_card("InitiateCheckout")


@frappe.whitelist()
def purchase_count(filters: dict | list | str | None = None):
	return event_card("Purchase")


@frappe.whitelist()
def get_ga4_summary():
	frappe.only_for("System Manager")
	return ga4.get_summary()


def ga4_event_card(metric):
	frappe.only_for("System Manager")
	try:
		totals = ga4.get_summary()["totals"]
	except Exception as error:
		frappe.logger("commera").warning("GA4 analytics card %s failed: %s", metric, error)
		totals = {}
	return {"value": cint(totals.get(metric)), "fieldtype": "Int"}


@frappe.whitelist()
def ga4_sessions_count(filters: dict | list | str | None = None):
	return ga4_event_card("sessions")


@frappe.whitelist()
def ga4_activeusers_count(filters: dict | list | str | None = None):
	return ga4_event_card("activeUsers")


@frappe.whitelist()
def ga4_pageview_count(filters: dict | list | str | None = None):
	return ga4_event_card("page_view")


@frappe.whitelist()
def ga4_viewitem_count(filters: dict | list | str | None = None):
	return ga4_event_card("view_item")


@frappe.whitelist()
def ga4_addtocart_count(filters: dict | list | str | None = None):
	return ga4_event_card("add_to_cart")


@frappe.whitelist()
def ga4_begincheckout_count(filters: dict | list | str | None = None):
	return ga4_event_card("begin_checkout")


@frappe.whitelist()
def ga4_purchase_count(filters: dict | list | str | None = None):
	return ga4_event_card("purchase")
