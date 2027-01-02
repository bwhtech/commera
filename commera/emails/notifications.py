import re
from html import unescape
from urllib.parse import quote, urljoin

import frappe
from frappe import _, _lt
from frappe.contacts.doctype.address.address import get_company_address
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.translate import print_language
from frappe.utils import (
	add_to_date,
	cint,
	cstr,
	flt,
	formatdate,
	get_url,
	now_datetime,
	strip_html,
	validate_email_address,
)
from frappe.utils.jinja import get_email_from_template
from markupsafe import Markup

from commera.catalog.images import get_item_images
from commera.checkout.charges import get_charge_amount
from commera.checkout.cod import COD_PAYMENT_MODE
from commera.customers.party import get_user_email
from commera.discounts.allocations import get_price_discount_rows
from commera.emails.merchant_templates import render_with_escaped_values
from commera.events.channels import CANCELLATION_REFUND_KEY, MANUAL_REFUND_EMAIL_FLAG
from commera.gift_cards.accounting import is_tax_exempt_placeholder
from commera.localization import Language, StorefrontLanguages
from commera.localization.formatter import Formatter
from commera.localization.market_prices import MarketPrices
from commera.orders.access import get_order_email_origin, get_order_link, set_order_access_key
from commera.orders.digital import needs_shipping
from commera.orders.payments import (
	REFUND_ORDER_REMARK_PREFIX,
	describe_payment_method,
	extract_payment_method,
	read_paid_orders,
)
from commera.orders.pickup import get_pickup_store, is_store_pickup
from commera.storefront.access import get_store_name
from commera.storefront.branding import get_configured_brand_assets

EMAIL_SUBJECTS = {
	"order_confirmation": _lt("Order {order_number} confirmed"),
	"order_cancelled": _lt("Order {order_number} is cancelled"),
	"back_in_stock": _lt("{item_name} is back in stock"),
	"order_link": _lt("Your link to order {order_number}"),
	"sign_in_code": _lt("Your {store_name} sign-in code"),
	"order_shipped": _lt("Your order {order_number} has shipped"),
	"order_delivered": _lt("Your order {order_number} was delivered"),
	"order_refunded": _lt("Your refund for order {order_number} is on its way"),
	"order_returned": _lt("We received your return for order {order_number}"),
	"payment_failed": _lt("Your payment to {store_name} didn't go through"),
	"quote_ready": _lt("Your quote {quote_id} is ready"),
	"wholesale_approved": _lt("Your {store_name} wholesale account is approved"),
	"abandoned_checkout": _lt("You left items in your cart at {store_name}"),
	"gift_card_issued": _lt("Your {store_name} gift card is ready"),
	"gift_card_received": _lt("You received a {store_name} gift card"),
	"gift_card_buyer_receipt": _lt("Your {store_name} gift card receipt"),
}
PICKUP_EMAIL_SUBJECTS = {"order_delivered": _lt("Your order {order_number} was picked up")}
EMAIL_LABELS = {
	"order_confirmation": {
		"label": _lt("Order confirmation"),
		"description": _lt("Sent when a shopper places an order."),
	},
	"order_cancelled": {
		"label": _lt("Order cancelled"),
		"description": _lt("Sent when an order is cancelled."),
	},
	"back_in_stock": {
		"label": _lt("Back in stock"),
		"description": _lt("Sent to shoppers waiting on a product when it is restocked."),
	},
	"order_link": {
		"label": _lt("Order link"),
		"description": _lt("Sent when a guest asks for the link to their order."),
	},
	"sign_in_code": {
		"label": _lt("Sign-in code"),
		"description": _lt("Sent when a shopper signs in with their email address."),
	},
	"order_shipped": {
		"label": _lt("Order shipped"),
		"description": _lt("Sent when a parcel leaves your store, with its tracking."),
	},
	"order_delivered": {
		"label": _lt("Order delivered"),
		"description": _lt("Sent when the carrier confirms delivery."),
	},
	"order_refunded": {
		"label": _lt("Refund issued"),
		"description": _lt("Sent when you refund all or part of an order."),
	},
	"order_returned": {
		"label": _lt("Return received"),
		"description": _lt("Sent when returned items reach your store."),
	},
	"payment_failed": {
		"label": _lt("Payment failed"),
		"description": _lt("Sent when a shopper's card payment does not go through."),
	},
	"quote_ready": {
		"label": _lt("Quote ready"),
		"description": _lt("Sent when a wholesale quote is ready for the buyer to review and pay."),
	},
	"wholesale_approved": {
		"label": _lt("Wholesale approved"),
		"description": _lt("Sent when you give a customer wholesale access."),
	},
	"abandoned_checkout": {
		"label": _lt("Abandoned checkout"),
		"description": _lt("Sent when a shopper leaves checkout before completing their order."),
	},
	"gift_card_issued": {
		"label": _lt("Gift card issued"),
		"description": _lt("Sent to the buyer or customer when a gift card is issued to them."),
	},
	"gift_card_received": {
		"label": _lt("Gift card received"),
		"description": _lt("Sent to a gift recipient with their gift card code and personal message."),
	},
	"gift_card_buyer_receipt": {
		"label": _lt("Gift card receipt"),
		"description": _lt("Sent to the buyer confirming a gift card purchased for a recipient."),
	},
}
CUSTOMER_EMAILS = tuple(EMAIL_SUBJECTS)
ALWAYS_ON_EMAILS = ("order_link", "sign_in_code")
DEFAULT_OFF_EMAILS = ("abandoned_checkout",)
EVENT_EMAILS = {
	"order_placed": "order_confirmation",
	"order_cancelled": "order_cancelled",
	"order_shipment_dispatched": "order_shipped",
	"order_delivered": "order_delivered",
	"order_refunded": "order_refunded",
	"order_returned": "order_returned",
}
PAYMENT_FAILED_STATUSES = ("Not Paid",)
PAYMENT_FAILED_EMAIL_INTERVAL_HOURS = 1
INVOICE_PRINT_FORMAT = "Commera Invoice"
ATTACHED_INVOICES = {"order_confirmation": False, "order_refunded": True}
EMAIL_WRAPPER = "templates/emails/commera_document.html"


def get_template_name(email: str) -> str:
	return f"commera_{email}"


def seed_customer_emails():
	settings = frappe.get_single("Commera Settings")
	existing = {row.email for row in settings.customer_emails}
	added = False
	for email in CUSTOMER_EMAILS:
		if email not in existing:
			settings.append(
				"customer_emails",
				{
					"email": email,
					"enabled": 0 if email in DEFAULT_OFF_EMAILS else 1,
					"template": get_template_name(email),
				},
			).db_insert()
			added = True
	if added:
		frappe.clear_document_cache("Commera Settings", "Commera Settings")


def validate_customer_emails(settings):
	seen = set()
	for row in settings.customer_emails:
		if row.email in seen:
			frappe.throw(_("The {0} email is listed twice.").format(row.email))
		seen.add(row.email)
		row.template = get_template_name(row.email)
		if row.email in ALWAYS_ON_EMAILS and not row.enabled:
			frappe.throw(
				_(
					"The {0} email cannot be turned off: shoppers need it to sign in or open their order."
				).format(row.email)
			)


def get_customer_email_setting(email: str):
	settings = frappe.get_cached_doc("Commera Settings")
	return next((row for row in settings.customer_emails if row.email == email), None)


def is_customer_email_enabled(email: str) -> bool:
	setting = get_customer_email_setting(email)
	return not setting or bool(setting.enabled)


def send_customer_email(
	email: str,
	recipients: list[str],
	args: dict,
	reference=None,
	language: str | None = None,
	now: bool = False,
	attachments: list[dict] | None = None,
	message_id: str | None = None,
):
	if not is_customer_email_enabled(email):
		return
	deliver_customer_email(
		email, recipients, args, reference, language, now, attachments, message_id=message_id
	)


def deliver_customer_email(
	email: str,
	recipients: list[str],
	args: dict,
	reference=None,
	language: str | None = None,
	now: bool = False,
	attachments: list[dict] | None = None,
	template_override: str | None = None,
	message_id: str | None = None,
):
	with print_language(language):
		args = {**args, "language": frappe.local.lang}
		setting = get_customer_email_setting(email)
		if template_override:
			setting = frappe._dict(email_template=template_override)
		content = get_email_content(email, setting, args)
		frappe.sendmail(
			recipients=recipients,
			message_id=message_id,
			**content,
			wrapper=EMAIL_WRAPPER,
			add_css=False,
			add_unsubscribe_link=False,
			attachments=attachments,
			reference_doctype=reference.doctype if reference else None,
			reference_name=reference.name if reference else None,
			now=now,
		)


def get_email_content(email: str, setting, args: dict) -> dict:
	if setting and setting.email_template:
		try:
			return render_email_template(setting.email_template, args)
		except Exception as error:
			if email not in ALWAYS_ON_EMAILS:
				raise
			# A sign-in template traceback can include the code in its render context.
			frappe.log_error(
				title=_("Custom {0} email failed, sent the built-in one").format(email),
				message=type(error).__name__ if email == "sign_in_code" else None,
			)
	subjects = EMAIL_SUBJECTS
	if (args.get("order") or {}).get("is_store_pickup"):
		subjects = EMAIL_SUBJECTS | PICKUP_EMAIL_SUBJECTS
	return {
		"subject": args.get("subject") or str(subjects[email]).format(**args),
		"template": get_template_name(email),
		"args": args,
	}


def render_email_template(template_name: str, args: dict) -> dict:
	template = frappe.get_doc("Email Template", template_name)
	values = dict(args)
	if template.use_html:
		values = template.inject_email_account(values)
		for field in ("email_signature", "email_footer"):
			values[field] = Markup(values.get(field) or "")
	return {
		"subject": template.get_formatted_subject(values),
		"message": render_with_escaped_values(
			template.response_ or "",
			lambda body: frappe.render_template(body, values),  # nosemgrep: frappe-ssti
		),
	}


def render_customer_email(email: str, args: dict) -> dict:
	args = {"language": frappe.local.lang, **args}
	content = get_email_content(email, get_customer_email_setting(email), args)
	if "message" in content:
		return {"subject": content["subject"], "html": content["message"]}
	html = get_email_from_template(content["template"], content["args"])[0]
	return {"subject": content["subject"], "html": html}


def send(event):
	if not frappe.flags.mute_emails and not EmailAccount.find_outgoing():
		return
	email = EVENT_EMAILS[event.name]
	sales_order = frappe.get_doc("Sales Order", event.reference_name)
	if email == "order_refunded":
		from commera.events.order_events import gateway_refund_status
		from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE

		payment_entry_name = event.data.get("payment_entry")
		is_gift_card_refund = bool(
			payment_entry_name
			and frappe.db.get_value("Payment Entry", payment_entry_name, "mode_of_payment")
			== GIFT_CARD_PAYMENT_MODE
		)
		if (
			not is_gift_card_refund
			and not event.data.get(MANUAL_REFUND_EMAIL_FLAG)
			and gateway_refund_status(payment_entry_name) != "Processed"
		):
			return
	recipient = get_order_recipient(sales_order)
	if recipient:
		send_order_email(email, sales_order, [recipient], event.data)


def get_order_recipient(sales_order) -> str | None:
	return sales_order.contact_email or get_portal_user_email(sales_order.customer)


def get_portal_user_email(customer: str) -> str | None:
	portal_users = frappe.get_all("Portal User", {"parent": customer}, pluck="user", limit=1)
	return get_user_email(portal_users[0]) if portal_users else None


def send_order_email(
	email: str,
	sales_order,
	recipients: list[str],
	event_data: dict | None = None,
	*,
	message_id: str | None = None,
):
	if not is_customer_email_enabled(email):
		return
	with print_language(sales_order.language):
		context = get_order_context(sales_order)
		if add_context := EMAIL_CONTEXT.get(email):
			add_context(context, sales_order, event_data or {})
		send_customer_email(
			email,
			recipients,
			context,
			reference=sales_order,
			language=sales_order.language,
			attachments=get_order_attachments(email, sales_order),
			message_id=message_id,
		)


def add_shipped_context(context: dict, sales_order, event_data: dict):
	shipped_lines = event_data.get("line_items")
	order = context["order"]
	if shipped_lines:
		order["parcel_items"] = get_parcel_items(sales_order, order["line_items"], shipped_lines)
		shipped_qty = sum(flt(line.get("qty")) for line in shipped_lines)
		order["partial"] = shipped_qty < sum(flt(row.qty) for row in sales_order.items)
	else:
		order["parcel_items"] = []
		order["partial"] = sales_order.get("custom_ecommerce_status") == "Partially Shipped"
	context["shipment"] = {
		"carrier": event_data.get("carrier"),
		"awb": event_data.get("awb"),
		"tracking_url": event_data.get("tracking_url"),
	}


def get_parcel_items(sales_order, order_items: list[dict], shipped_lines: list[dict]) -> list[dict]:
	ordered_qty = {}
	for row in sales_order.items:
		ordered_qty[row.item_code] = ordered_qty.get(row.item_code, 0) + flt(row.qty)
	items_by_code = {item["item_code"]: item for item in order_items}
	parcel_items = []
	for line in shipped_lines:
		item = items_by_code.get(line.get("item_code"))
		if not item or not ordered_qty.get(item["item_code"]):
			continue
		share = flt(line.get("qty")) / ordered_qty[item["item_code"]]
		parcel_items.append(
			{
				**item,
				"qty": f"{flt(line.get('qty')):g}",
				"amount": item["amount"] * share,
				"was_amount": item["was_amount"] * share if item["was_amount"] else None,
			}
		)
	return parcel_items


def add_delivered_context(context: dict, sales_order, event_data: dict):
	from commera.orders.return_window import get_next_return_by, get_return_coverage
	from commera.orders.returns import read_return_windows

	windows = read_return_windows(sales_order.name)
	return_by = get_next_return_by(windows)
	formatter = Formatter(Language.from_code(frappe.local.lang))
	order = context["order"]
	order["return_by"] = formatter.date(return_by, "long") if return_by else None
	order["return_coverage"] = get_return_coverage(windows)
	item_names = {
		item["item_code"]: ", ".join(part for part in (item["item_name"], item["variant"]) if part)
		for item in order["line_items"]
	}
	order["return_dates"] = [
		{
			"items": " · ".join(
				f"{item_names.get(item_code, item_code)} ({qty:g})"
				for item_code, qty in window["items"].items()
			),
			"return_by": formatter.date(window["return_by"], "long"),
		}
		for window in windows
		if window["is_open"]
	]


def add_cancelled_context(context: dict, sales_order, event_data: dict):
	refund = event_data.get(CANCELLATION_REFUND_KEY)
	if refund is None:
		payment = read_paid_orders([sales_order.name]).get(sales_order.name) or {}
		refund = max(flt(sales_order.advance_paid) - flt(payment.get("refunded")), 0.0)
	context["order"]["paid_amount"] = refund


def add_refunded_context(context: dict, sales_order, event_data: dict):
	from commera.gift_cards.presentation import get_refund_payment_method_details

	details = get_refund_payment_method_details(event_data.get("payment_entry"))
	posting_date = details.get("posting_date")
	is_manual = bool(event_data.get(MANUAL_REFUND_EMAIL_FLAG))
	if is_manual:
		context["subject"] = _("Your refund for order {0}").format(sales_order.name)
	context["refund"] = {
		"amount": flt(event_data.get("amount")),
		"refunded_on": formatdate(posting_date) if posting_date else None,
		"method": details["method"],
		"is_manual": is_manual,
		**(get_manual_refund_methods(event_data["payment_entry"]) if is_manual else {}),
		"is_gift_card": details["is_gift_card"],
		"masked_code": details["masked_code"],
	}


def get_manual_refund_methods(payment_entry_name: str) -> dict:
	refund = frappe.db.get_value(
		"Payment Entry",
		payment_entry_name,
		["mode_of_payment", "remarks", "reference_no", "party_type", "party", "company"],
		as_dict=True,
	)
	if not cstr(refund.remarks).startswith(REFUND_ORDER_REMARK_PREFIX):
		return {"method": describe_payment_method(refund.mode_of_payment), "original_method": None}
	receipts = frappe.get_all(
		"Payment Entry",
		filters={
			"payment_type": "Receive",
			"docstatus": 1,
			"reference_no": refund.reference_no,
			"party_type": refund.party_type,
			"party": refund.party,
			"company": refund.company,
		},
		fields=["mode_of_payment", "remarks"],
		order_by="creation asc",
	)
	methods = dict.fromkeys(_(extract_payment_method(receipt)) for receipt in receipts)
	return {"method": None, "original_method": ", ".join(methods)}


def add_returned_context(context: dict, sales_order, event_data: dict):
	note = event_data.get("delivery_note")
	return_lines = frappe.get_all(
		"Delivery Note Item",
		filters={
			"against_sales_order": sales_order.name,
			"parenttype": "Delivery Note",
			"docstatus": 1,
			"qty": ("<", 0),
			**({"parent": note} if note else {}),
		},
		fields=["parent", "item_code", "item_name", "qty", "creation"],
		order_by="creation desc",
	)
	latest_return = return_lines[0].parent if return_lines else None
	received_on = return_lines[0].creation if return_lines else None
	context["returned"] = {
		"name": latest_return,
		"received_on": formatdate(received_on) if received_on else None,
		"items": get_parcel_items(
			sales_order,
			context["order"]["line_items"],
			[
				{"item_code": line.item_code, "qty": abs(flt(line.qty))}
				for line in return_lines
				if line.parent == latest_return
			],
		),
	}


EMAIL_CONTEXT = {
	"order_shipped": add_shipped_context,
	"order_delivered": add_delivered_context,
	"order_cancelled": add_cancelled_context,
	"order_refunded": add_refunded_context,
	"order_returned": add_returned_context,
}


def send_payment_failed_email(payment_request):
	if payment_request.status not in PAYMENT_FAILED_STATUSES or payment_request.ref_doctype != "Quotation":
		return
	before_save = payment_request.get_doc_before_save()
	if before_save and before_save.status in PAYMENT_FAILED_STATUSES:
		return
	if has_recent_payment_failure(payment_request):
		return
	quotation = frappe.get_doc("Quotation", payment_request.ref_docname)
	recipient = quotation.contact_email or payment_request.customer_email
	if not recipient or not is_customer_email_enabled("payment_failed"):
		return
	with print_language(quotation.language):
		send_customer_email(
			"payment_failed",
			[recipient],
			get_payment_failed_context(quotation, payment_request),
			reference=quotation,
			language=quotation.language,
		)


def has_recent_payment_failure(payment_request) -> bool:
	"""A shopper who tries again after a failed prompt gets one email per hour, not one per attempt."""
	return bool(
		frappe.db.exists(
			payment_request.doctype,
			{
				"ref_doctype": payment_request.ref_doctype,
				"ref_docname": payment_request.ref_docname,
				"status": ("in", PAYMENT_FAILED_STATUSES),
				"name": ("!=", payment_request.name),
				"modified": (">", add_to_date(now_datetime(), hours=-PAYMENT_FAILED_EMAIL_INTERVAL_HOURS)),
			},
		)
	)


def get_payment_failed_context(quotation, payment_request) -> dict:
	items = get_order_items(quotation)
	total = get_charge_amount(quotation)
	languages = StorefrontLanguages.load()
	language = languages.find(quotation.language) or languages.default
	is_b2b_quote = bool(cint(quotation.get("commera_is_b2b_quote")))
	return_url = (
		get_url(get_quote_path(quotation)) if is_b2b_quote else get_url(f"/{language.code.lower()}/cart")
	)
	return {
		"brand": get_brand_context(quotation.company),
		"store_name": get_store_name(),
		"first_name": (quotation.customer_name or "").split(" ")[0],
		"is_b2b_quote": is_b2b_quote,
		"cart_url": return_url,
		"payment": {"amount": flt(payment_request.amount), "method": payment_request.gateway},
		"order": {
			"name": quotation.name,
			"currency": quotation.currency,
			"line_items": items,
			"totals": get_order_totals(quotation, items, total),
		},
	}


def get_quote_path(quotation) -> str:
	"""The buyer's page for one quote, in the language the quote was requested in."""
	languages = StorefrontLanguages.load()
	language = languages.find(quotation.language) or languages.default
	return f"/{language.code.lower()}/account/quotes/detail?id={quote(quotation.name)}"


def send_quote_ready_email(quotation):
	recipient = quotation.contact_email
	if not recipient or not is_customer_email_enabled("quote_ready"):
		return
	from commera.b2b.quotes import get_quote_cod_fee, quote_display_id

	items = get_order_items(quotation)
	total = get_charge_amount(quotation)
	display_id = quote_display_id(quotation.name)
	quote_url = get_url(get_quote_path(quotation))
	context = {
		"brand": get_brand_context(quotation.company),
		"store_name": get_store_name(),
		"first_name": (quotation.customer_name or "").split(" ")[0],
		"quote_id": display_id,
		"quote_url": quote_url,
		"quote": {
			"display_id": display_id,
			"total": total,
			"currency": quotation.currency,
			"valid_till": formatdate(quotation.valid_till) if quotation.valid_till else "",
			"cod_fee": get_quote_cod_fee(quotation),
		},
		"order": {
			"name": quotation.name,
			"currency": quotation.currency,
			"line_items": items,
			"totals": get_order_totals(quotation, items, total),
		},
	}
	with print_language(quotation.language):
		send_customer_email(
			"quote_ready",
			[recipient],
			context,
			reference=quotation,
			language=quotation.language,
		)


def get_wholesale_approved_context(customer_name: str | None, account_email: str, language: Language) -> dict:
	origin = get_order_email_origin()
	return {
		"brand": get_brand_context(origin=origin),
		"store_name": get_store_name(),
		"first_name": (customer_name or "").split(" ")[0],
		"account_email": account_email,
		"wholesale_url": urljoin(origin, f"/{language.code.lower()}/b2b/apply"),
	}


def send_wholesale_approved_email(customer) -> str | None:
	recipient = validate_email_address(get_portal_user_email(customer.name) or customer.email_id or "")
	if not recipient or not is_customer_email_enabled("wholesale_approved"):
		return None
	if not frappe.flags.mute_emails and not EmailAccount.find_outgoing():
		return None
	languages = StorefrontLanguages.load()
	language = languages.find(customer.language) or languages.default
	with print_language(language.code):
		send_customer_email(
			"wholesale_approved",
			[recipient],
			get_wholesale_approved_context(customer.customer_name, recipient, language),
			reference=customer,
			language=language.code,
		)
	return recipient


def get_invoice_print_format() -> str:
	return (
		frappe.get_cached_value("Commera Settings", "Commera Settings", "print_format")
		or INVOICE_PRINT_FORMAT
	)


def get_order_attachments(email: str, sales_order) -> list[dict]:
	is_return = ATTACHED_INVOICES.get(email)
	if is_return is None or (not is_return and sales_order.custom_ecommerce_payment_mode == COD_PAYMENT_MODE):
		return []
	invoices = frappe.get_all(
		"Sales Invoice",
		filters=[
			["Sales Invoice Item", "sales_order", "=", sales_order.name],
			["docstatus", "=", 1],
			["is_return", "=", int(is_return)],
		],
		pluck="name",
		order_by="creation desc",
		limit=1,
	)
	return [
		{
			"print_format_attachment": 1,
			"doctype": "Sales Invoice",
			"name": invoice,
			"print_format": get_invoice_print_format(),
			"lang": frappe.local.lang,
		}
		for invoice in invoices
	]


def get_brand_context(company: str | None = None, *, origin: str | None = None) -> dict:
	company = company or frappe.get_cached_doc("Commera Settings").company
	name = get_store_name() or company or ""
	logo = get_configured_brand_assets()["logo"]
	origin = origin or get_url()
	company_address = get_company_address(company).get("company_address_display") if company else None
	return {
		"name": name,
		"initial": name[:1].upper(),
		"logo": urljoin(origin, logo) if logo else None,
		"url": origin,
		"legal_name": company,
		"address": ", ".join(get_address_lines(company_address)),
		"tax_id": frappe.get_cached_value("Company", company, "tax_id") if company else None,
	}


def get_order_context(sales_order) -> dict:
	set_order_access_key(sales_order)
	order_link = get_order_link(sales_order)
	total = get_charge_amount(sales_order)
	items = get_order_items(sales_order)
	return {
		"brand": get_brand_context(sales_order.company, origin=get_order_email_origin()),
		"order_number": sales_order.name,
		"store_name": get_store_name(),
		"first_name": (sales_order.customer_name or "").split(" ")[0],
		"order": {
			"name": sales_order.name,
			"transaction_date": formatdate(sales_order.transaction_date),
			"currency": sales_order.currency,
			"line_items": items,
			"totals": get_order_totals(sales_order, items, total),
			"paid_amount": flt(sales_order.advance_paid),
			"payment_mode": describe_payment_method(sales_order.custom_ecommerce_payment_mode),
			"is_digital_only": not needs_shipping(sales_order),
			"is_store_pickup": is_store_pickup(sales_order),
			"pickup_store": get_pickup_store(sales_order),
			"contact_mobile": sales_order.contact_mobile,
			"tax_id": sales_order.tax_id,
			**get_order_addresses(sales_order),
			"facts": get_order_facts(sales_order, total),
			"link": order_link,
			"links": [{"label": _("Track order"), "url": order_link}] if order_link else [],
		},
	}


def get_order_items(sales_order) -> list[dict]:
	item_codes = [row.item_code for row in sales_order.items]
	images = get_item_images(item_codes)
	variants = get_variant_labels(item_codes)
	items = []
	for row in sales_order.items:
		amount = flt(row.amount) + flt(row.get("custom_code_discount")) * flt(row.qty)
		was_amount = flt(row.price_list_rate) * flt(row.qty)
		image = images.get(row.item_code) or row.image
		items.append(
			{
				"item_code": row.item_code,
				"item_name": row.item_name,
				"variant": variants.get(row.item_code),
				"qty": f"{flt(row.qty):g}",
				"amount": amount,
				"was_amount": was_amount if was_amount > amount else None,
				"image": get_url(image) if image else None,
			}
		)
	return items


def get_variant_labels(item_codes: list[str]) -> dict:
	if not item_codes:
		return {}
	attribute = frappe.qb.DocType("Item Variant Attribute")
	rows = (
		frappe.qb.from_(attribute)
		.select(attribute.parent, attribute.attribute_value)
		.where(
			(attribute.parenttype == "Item")
			& attribute.parent.isin(item_codes)
			& (attribute.attribute_value.notnull())
			& (attribute.attribute_value != "")
		)
		.orderby(attribute.idx)
	).run(as_dict=True)
	values_by_item = {}
	for row in rows:
		values_by_item.setdefault(row.parent, []).append(row.attribute_value)
	return {item_code: ", ".join(values) for item_code, values in values_by_item.items()}


def get_order_totals(sales_order, items: list[dict], total: float) -> dict:
	from commera.gift_cards.presentation import get_order_payment_breakdown

	taxes = [tax for tax in sales_order.taxes if not is_tax_exempt_placeholder(tax)]
	charges = [tax for tax in taxes if not tax.included_in_print_rate]
	included = [tax for tax in taxes if tax.included_in_print_rate]
	rounding = 0 if sales_order.is_rounded_total_disabled() else flt(sales_order.rounding_adjustment)
	return {
		"subtotal": sum(item["amount"] for item in items),
		"discounts": get_price_discount_rows(sales_order),
		"charges": [
			{"label": tax.description or tax.account_head, "amount": flt(tax.tax_amount)} for tax in charges
		]
		+ ([{"label": _("Rounding"), "amount": rounding}] if rounding else []),
		"included_taxes": [
			{"label": tax.description or tax.account_head, "amount": flt(tax.tax_amount)} for tax in included
		],
		"total": total,
		"payment_breakdown": get_order_payment_breakdown(sales_order),
	}


def get_order_addresses(sales_order) -> dict:
	address_names = {sales_order.shipping_address_name, sales_order.customer_address} - {None, ""}
	titles = dict(
		frappe.get_all(
			"Address",
			filters={"name": ("in", list(address_names))},
			fields=["name", "address_title"],
			as_list=True,
		)
		if address_names
		else ()
	)
	shipping_lines = get_address_lines(sales_order.shipping_address)
	shipping = (
		{
			"name": titles.get(sales_order.shipping_address_name) or sales_order.customer_name,
			"lines": shipping_lines,
		}
		if shipping_lines
		else None
	)
	billing = None
	if sales_order.customer_address and sales_order.customer_address != sales_order.shipping_address_name:
		billing = {
			"name": titles.get(sales_order.customer_address) or sales_order.customer_name,
			"lines": get_address_lines(sales_order.address_display),
		}
	if not needs_shipping(sales_order) or is_store_pickup(sales_order):
		return {"shipping": None, "billing": billing or shipping}
	return {"shipping": shipping, "billing": billing}


def get_address_lines(address_display: str | None) -> list[str]:
	lines = re.split(r"<br\s*/?>|\n", address_display or "")
	cleaned_lines = (unescape(strip_html(line)).strip().strip(",") for line in lines)
	return [line for line in cleaned_lines if line]


def get_order_facts(sales_order, total: float) -> list[dict]:
	from commera.gift_cards.accounting import GIFT_CARD_PAYMENT_MODE
	from commera.gift_cards.presentation import get_order_payment_breakdown

	payment_mode = sales_order.custom_ecommerce_payment_mode
	breakdown = get_order_payment_breakdown(sales_order)
	payment_title = describe_payment_method(payment_mode) if payment_mode else None
	if breakdown["has_gift_cards"]:
		if not payment_mode or payment_mode == GIFT_CARD_PAYMENT_MODE:
			payment_title = _("Gift Card")
		else:
			payment_title = _("{0} + Gift Card").format(describe_payment_method(payment_mode))
		payment_detail = _("Paid") if breakdown["remaining_due"] <= 0 else None
	elif payment_mode == COD_PAYMENT_MODE:
		payment_detail = _("Pay at pickup") if is_store_pickup(sales_order) else _("Pay on delivery")
	elif flt(sales_order.advance_paid) and flt(sales_order.advance_paid) >= flt(total):
		payment_detail = _("Paid")
	else:
		payment_detail = None
	delivery = (
		_("Store pickup")
		if sales_order.get("custom_is_store_pickup")
		else sales_order.get("custom_delivery_option")
	)
	facts = []
	if payment_title:
		facts.append({"label": _("Payment"), "title": payment_title, "detail": payment_detail})
	if delivery:
		facts.append({"label": _("Delivery"), "title": delivery, "detail": None})
	return facts


def get_back_in_stock_context(item_code: str, style_attribute_variant) -> dict:
	prices = MarketPrices.of(None)
	sale, compare_at = prices.get_base_rates([item_code])
	price = prices.price(sale.get(item_code), compare_at.get(item_code))
	image = get_item_images([item_code]).get(item_code)
	return {
		"brand": get_brand_context(),
		"store_name": get_store_name(),
		"item_name": style_attribute_variant.display_name,
		"currency": prices.currency,
		"product": {
			"item_name": style_attribute_variant.display_name,
			"variant": get_variant_labels([item_code]).get(item_code),
			"price": price,
			"was_price": prices.compare_at(price, compare_at.get(item_code)),
			"image": get_url(image) if image else None,
		},
	}


def get_abandoned_checkout_context(
	checkout,
	*,
	live_items: list[dict] | None = None,
	live_total: float | None = None,
	currency: str | None = None,
) -> dict:
	from commera.abandoned_checkout.recovery import (
		MAX_EMAIL_LINE_ITEMS,
		get_live_recovery_items,
		get_recovery_url,
		get_unsubscribe_url,
	)

	if live_items is None or live_total is None or currency is None:
		live_items, live_total, currency = get_live_recovery_items(checkout)
	visible_items = live_items[:MAX_EMAIL_LINE_ITEMS]
	remaining_count = max(len(live_items) - MAX_EMAIL_LINE_ITEMS, 0)
	first_name = (checkout.customer_name or "").strip().split(" ")[0]
	return {
		"brand": get_brand_context(origin=get_order_email_origin()),
		"store_name": get_store_name(),
		"first_name": first_name,
		"recovery_url": get_recovery_url(checkout),
		"unsubscribe_url": get_unsubscribe_url(checkout.email, checkout.language),
		"remaining_products_count": remaining_count,
		"cart": {
			"name": checkout.name,
			"currency": currency,
			"line_items": visible_items,
			"totals": {
				"subtotal": flt(live_total),
				"discounts": [],
				"charges": [],
				"included_taxes": [],
				"total": flt(live_total),
			},
		},
	}


def send_abandoned_checkout_email(
	checkout,
	*,
	audience: str = "Email Subscribers",
	email_template: str | None = None,
	allow_resend: bool = False,
) -> dict:
	from commera.abandoned_checkout.recovery import get_live_recovery_items, get_suppression_reason

	if not allow_resend and not is_customer_email_enabled("abandoned_checkout"):
		reason = _("Abandoned checkout email is turned off.")
		checkout.db_set(
			{"recovery_email_status": "Suppressed", "suppression_reason": reason},
			update_modified=False,
		)
		return {"status": "Suppressed", "reason": reason}

	if reason := get_suppression_reason(checkout, audience=audience, allow_resend=allow_resend):
		checkout.db_set(
			{"recovery_email_status": "Suppressed", "suppression_reason": reason},
			update_modified=False,
		)
		return {"status": "Suppressed", "reason": reason}

	live_items, live_total, currency = get_live_recovery_items(checkout)
	if not frappe.flags.mute_emails and not EmailAccount.find_outgoing():
		reason = _("No outgoing email account is configured.")
		checkout.db_set(
			{"recovery_email_status": "Suppressed", "suppression_reason": reason},
			update_modified=False,
		)
		return {"status": "Suppressed", "reason": reason}

	with print_language(checkout.language):
		context = get_abandoned_checkout_context(
			checkout, live_items=live_items, live_total=live_total, currency=currency
		)
		deliver_customer_email(
			"abandoned_checkout",
			[checkout.email],
			context,
			reference=checkout,
			language=checkout.language,
			template_override=email_template,
		)
	checkout.db_set(
		{
			"recovery_email_status": "Sent",
			"recovery_email_sent_at": now_datetime(),
			"suppression_reason": None,
		},
		update_modified=False,
	)
	return {"status": "Sent", "recipient": checkout.email}
