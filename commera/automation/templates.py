"""Curated merchant starter templates for Commera's visual Automation Builder."""

from collections.abc import Callable

import frappe
from frappe import _
from frappe.utils import cstr

from commera.automation.compat import flow_written_by_commera
from commera.automation.reference_flows import EVENT_MATCHED_CONDITION

TEMPLATE_CATEGORIES = ("Retention", "Operations", "Reviews", "Wholesale")
QUOTE_REMINDER_STEP_KEY = "send_quote_reminder"
# Dates cannot be compared to today here, so SendQuoteReminder re-checks validity when it runs.
QUOTE_REMINDER_FILTERS = [
	["commera_is_b2b_quote", "=", 1],
	["commera_b2b_quote_status", "=", "Quoted"],
	["commera_b2b_sales_order", "is", "not set"],
	["order_type", "=", "Sales"],
	["status", "=", "Open"],
]


def build_post_delivery_review_request(user: str) -> dict:
	return {
		"title": "Post-delivery review request",
		"document_type": "Sales Order",
		"trigger_type": "Custom Event",
		"custom_event": "commera.order_delivered",
		"filters": frappe.as_json([]),
		"revalidate_on_run": 0,
		"actions": [
			{
				"idx": 1,
				"step_key": "wait_five_days",
				"step_type": "Wait",
				"target": "trigger",
				"params": frappe.as_json({"value": 5, "unit": "Days"}),
			},
			{
				"idx": 2,
				"step_key": "send_review_email",
				"step_type": "Action",
				"action_type": "SendStoreEmail",
				"target": "trigger",
				"params": frappe.as_json(
					{
						"subject": "How did you like your order {{ doc.name }}?",
						"heading": "Enjoying your purchase?",
						"message": "Hi {{ doc.customer_name }},\n\n"
						"Your order {{ doc.name }} was delivered a few days ago. "
						"We would love to hear what you think. Open the product in our store to leave a quick review.",
						"button_label": "Browse products",
						"button_url": "/products",
					}
				),
			},
		],
	}


def build_high_value_order_alert(user: str) -> dict:
	return {
		"title": "High-value order alert",
		"document_type": "Sales Order",
		"trigger_type": "Custom Event",
		"custom_event": "commera.order_paid",
		"filters": frappe.as_json([["grand_total", ">=", 500]]),
		"revalidate_on_run": 0,
		"actions": [
			{
				"idx": 1,
				"step_key": "notify_team",
				"step_type": "Action",
				"action_type": "SendNotification",
				"target": "trigger",
				"params": frappe.as_json(
					{
						"channel": "Email",
						"recipients": [user],
						"subject": "High-value order paid: {{ doc.name }}",
						"message": "{{ doc.customer_name }} paid {{ doc.currency }} {{ doc.grand_total }} "
						"for order {{ doc.name }}.",
					}
				),
			},
		],
	}


def build_win_back_campaign(user: str) -> dict:
	return {
		"title": "60-day customer win-back",
		"document_type": "Sales Order",
		"trigger_type": "Custom Event",
		"custom_event": "commera.order_delivered",
		"filters": frappe.as_json([]),
		"relationships": frappe.as_json([{"alias": "customer", "relationship": "customer"}]),
		"revalidate_on_run": 0,
		"actions": [
			{
				"idx": 1,
				"step_key": "wait_for_repeat_order",
				"step_type": "WaitForEvent",
				"target": "trigger",
				"params": frappe.as_json(
					{
						"event_name": "commera.store_order_placed",
						"correlation_key": "{{ doc.customer }}",
						"timeout_value": 60,
						"timeout_unit": "Days",
					}
				),
			},
			{
				"idx": 2,
				"step_key": "wait_for_repeat_order_outcome",
				"step_type": "If",
				"target": "trigger",
				"step_condition": EVENT_MATCHED_CONDITION,
			},
			{
				"idx": 3,
				"step_key": "send_win_back_email",
				"step_type": "Action",
				"action_type": "SendStoreEmail",
				"target": "trigger",
				"parent_step": 2,
				"branch": "Else",
				# Re-check at send time so orders placed before the wait started still suppress win-back.
				"related_condition": frappe.as_json(
					{
						"type": "RelatedNotExists",
						"source": "customer",
						"relationship": "store_orders",
						"filters": [
							["name", "!=", "{{ trigger.name }}"],
							["creation", ">=", "{{ trigger.creation }}"],
						],
					}
				),
				"params": frappe.as_json(
					{
						"subject": "We miss you, see what is new",
						"heading": "It has been a while, {{ doc.customer_name }}",
						"message": "We have added new arrivals since your last order. "
						"Stop by the store anytime to see what is new.",
						"button_label": "Browse new arrivals",
						"button_url": "/products",
						"audience": "Email Subscribers",
					}
				),
			},
		],
	}


def build_low_rating_review_alert(user: str) -> dict:
	return {
		"title": "Low-rating review alert",
		"document_type": "Product Review",
		"trigger_type": "Doc Created",
		"filters": frappe.as_json([["rating", "<=", 2]]),
		"revalidate_on_run": 0,
		"actions": [
			{
				"idx": 1,
				"step_key": "alert_support",
				"step_type": "Action",
				"action_type": "SendNotification",
				"target": "trigger",
				"params": frappe.as_json(
					{
						"channel": "Email",
						"recipients": [user],
						"subject": "Low product review ({{ doc.rating }}/5) needs attention",
						"message": "A {{ doc.rating }}-star review was submitted on {{ doc.item_style or doc.variant }}: "
						"{{ doc.review_title or doc.comment or '' }}",
					}
				),
			},
		],
	}


def build_auto_publish_verified_reviews(user: str) -> dict:
	return {
		"title": "Auto-publish 5-star verified reviews",
		"document_type": "Product Review",
		"trigger_type": "Doc Created",
		"filters": frappe.as_json([["rating", "=", 5], ["verified_purchase", "=", 1]]),
		"revalidate_on_run": 1,
		"actions": [
			{
				"idx": 1,
				"step_key": "publish_review",
				"step_type": "Action",
				"action_type": "SetFieldValue",
				"target": "trigger",
				"params": frappe.as_json({"field": "is_published", "value": "1"}),
			},
		],
	}


def build_b2b_quote_followup(user: str) -> dict:
	return {
		"title": "B2B quote follow-up",
		"document_type": "Quotation",
		"trigger_type": "Doc Submitted",
		"filters": frappe.as_json(QUOTE_REMINDER_FILTERS),
		"revalidate_on_run": 1,
		"actions": [
			{
				"idx": 1,
				"step_key": "wait_three_days",
				"step_type": "Wait",
				"target": "trigger",
				"params": frappe.as_json({"value": 3, "unit": "Days"}),
			},
			{
				"idx": 2,
				"step_key": QUOTE_REMINDER_STEP_KEY,
				"step_type": "Action",
				"action_type": "SendQuoteReminder",
				"target": "trigger",
				"params": frappe.as_json(
					{
						"subject": "Following up on your quote {{ doc.name }}",
						"heading": "Your wholesale quote is still waiting",
						"message": "Hi {{ doc.customer_name }},\n\n"
						"Just checking in on quote {{ doc.name }}. Reply anytime if you need changes or "
						"are ready to place your order.",
					}
				),
			},
		],
	}


TEMPLATE_CATALOG: tuple[dict, ...] = (
	{
		"id": "post_delivery_review",
		"title": "Post-delivery review request",
		"description": "Wait 5 days after delivery, then send a branded email inviting a product review.",
		"category": "Retention",
		"icon": "lucide-star",
		"document_type": "Sales Order",
		"trigger_type": "Custom Event",
		"custom_event": "commera.order_delivered",
		"step_count": 2,
		"build": build_post_delivery_review_request,
	},
	{
		"id": "win_back_60d",
		"title": "60-day customer win-back",
		"description": "Wait up to 60 days after delivery. If no repeat order arrives, send a comeback email.",
		"category": "Retention",
		"icon": "lucide-heart-handshake",
		"document_type": "Sales Order",
		"trigger_type": "Custom Event",
		"custom_event": "commera.order_delivered",
		"step_count": 2,
		"build": build_win_back_campaign,
	},
	{
		"id": "high_value_order_alert",
		"title": "High-value order alert",
		"description": "Get an email alert when a paid store order passes an editable amount threshold.",
		"category": "Operations",
		"icon": "lucide-bell-ring",
		"document_type": "Sales Order",
		"trigger_type": "Custom Event",
		"custom_event": "commera.order_paid",
		"step_count": 1,
		"build": build_high_value_order_alert,
	},
	{
		"id": "low_rating_review_alert",
		"title": "Low-rating review alert",
		"description": "Get an email alert when a 1- or 2-star review arrives so you can respond fast.",
		"category": "Reviews",
		"icon": "lucide-message-square-warning",
		"document_type": "Product Review",
		"trigger_type": "Doc Created",
		"custom_event": "",
		"step_count": 1,
		"build": build_low_rating_review_alert,
	},
	{
		"id": "auto_publish_five_star",
		"title": "Auto-publish 5-star verified reviews",
		"description": "Publish verified 5-star reviews automatically as soon as shoppers submit them.",
		"category": "Reviews",
		"icon": "lucide-badge-check",
		"document_type": "Product Review",
		"trigger_type": "Doc Created",
		"custom_event": "",
		"step_count": 1,
		"build": build_auto_publish_verified_reviews,
	},
	{
		"id": "b2b_quote_followup",
		"title": "B2B quote follow-up",
		"description": "Wait 3 days after you send a wholesale quote, then remind the buyer if they can still pay it.",
		"category": "Wholesale",
		"icon": "lucide-file-text",
		"document_type": "Quotation",
		"trigger_type": "Doc Submitted",
		"custom_event": "",
		"step_count": 2,
		"build": build_b2b_quote_followup,
	},
)

TEMPLATES_BY_ID: dict[str, dict] = {item["id"]: item for item in TEMPLATE_CATALOG}


def list_automation_templates() -> list[dict]:
	return [
		{key: value for key, value in template.items() if key != "build"} for template in TEMPLATE_CATALOG
	]


def create_flow_from_template(template_id: str) -> dict:
	template = TEMPLATES_BY_ID.get(cstr(template_id).strip())
	if not template:
		frappe.throw(_("Unknown automation template: {0}").format(template_id))

	user = frappe.session.user
	builder: Callable[[str], dict] = template["build"]
	payload = builder(user)
	title = unique_flow_title(payload["title"])

	flow = frappe.get_doc(
		{
			"doctype": "Automation Flow",
			**payload,
			"title": title,
			"enabled": 0,
			"run_as": "Automation User",
			"automation_user": user,
			"stop_on_error": 1,
		}
	)
	with flow_written_by_commera():
		flow.insert()
	return {"name": flow.name, "title": flow.title}


def unique_flow_title(base_title: str) -> str:
	existing = set(
		frappe.get_all(
			"Automation Flow",
			filters={"title": ["like", f"{base_title}%"]},
			pluck="title",
		)
	)
	if base_title not in existing:
		return base_title
	suffix = 2
	while f"{base_title} ({suffix})" in existing:
		suffix += 1
	return f"{base_title} ({suffix})"
