# Copyright (c) 2026, company@bwhstudios.com and Contributors
# Integration tests for Gift Card native webhooks and Frappe Automation Flow integration (#950).

from __future__ import annotations

from unittest.mock import patch

import frappe
from bwh_payments_core.connectors.stripe.stub import StubStripeClient
from frappe.automation_engine import runner
from frappe.automation_engine.actions.base import AutomationParamError, get_action
from frappe.automation_engine.events import registered_events
from frappe.automation_engine.relationships import resolve_one
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_to_date, flt, today

from commera.api.admin.refunds import create_order_refund
from commera.automation.actions import SendStoreEmail
from commera.events.delivery import run_app_deliveries
from commera.events.outbox import fire_event
from commera.gift_cards import ledger
from commera.gift_cards.accounting import (
	ensure_gift_card_accounting,
	get_gift_card_liability_gl_balance,
)
from commera.gift_cards.codes import get_gift_card_secret_code, normalize_gift_card_code
from commera.gift_cards.products import create_gift_card_product
from commera.gift_cards.recipient import now_utc

activate_scheduled_gift_cards = ledger.activate_scheduled_gift_cards
credit_gift_card = ledger.credit
debit_gift_card = ledger.debit
disable_gift_card = ledger.disable
expire_overdue_gift_cards = ledger.expire_overdue_gift_cards
freeze_gift_card = ledger.freeze
issue_gift_card = ledger.issue
unfreeze_gift_card = ledger.unfreeze
update_gift_card = ledger.update
from commera.emails.notifications import seed_customer_emails
from commera.events.webhooks import deliver, get_event_groups
from commera.gift_cards.settings import save_gift_card_settings_values
from commera.platform.roles import COMMERA_ADMIN, add_commera_roles
from commera.platform.store_config import get_store_currency
from commera.sdk.events import WEBHOOK_EVENTS, CommeraEvent
from commera.tests.test_admin_customers import make_customer, make_item, make_webshop_order
from commera.tests.test_admin_orders import COMPANY, ensure_fiscal_year
from commera.tests.test_gift_cards_checkout_refunds import GiftCardCheckoutBase
from commera.tests.test_order_access import make_staff_user
from commera.tests.test_webhooks import (
	EVENT_HEADER,
	EVENT_ID_HEADER,
	SECRET,
	SIGNATURE_HEADER,
	get_logs,
	make_response,
	make_webhook,
	reset_webhooks,
	sign,
)

GIFT_CARD_WEBHOOK_EVENTS = (
	"gift_card_issued",
	"gift_card_updated",
	"gift_card_redeemed",
	"gift_card_credited",
	"gift_card_debited",
	"gift_card_disabled",
	"gift_card_expired",
)
FORBIDDEN_SECRET_KEYS = ("code", "code_secret", "code_hash", "public_token")


def assert_no_gift_card_secrets(
	test_case: IntegrationTestCase,
	card_name: str,
	texts: list[str],
	payloads: list[dict],
	*,
	plaintext_code: str | None = None,
) -> None:
	secret_code = plaintext_code or get_gift_card_secret_code(card_name)
	normalized = normalize_gift_card_code(secret_code)
	code_hash, public_token = frappe.db.get_value(
		"Commera Gift Card", card_name, ["code_hash", "public_token"]
	)
	forbidden_values = [value for value in (secret_code, normalized, code_hash, public_token) if value]
	for text in texts:
		if not text:
			continue
		for secret in forbidden_values:
			test_case.assertNotIn(secret, text)
	for payload in payloads:
		for key in FORBIDDEN_SECRET_KEYS:
			test_case.assertNotIn(key, payload)


class TestGiftCardWebhooks(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_fiscal_year()

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.set_user("Administrator")
		frappe.flags.mute_emails = True
		reset_webhooks(self)
		frappe.db.after_commit.reset()
		save_gift_card_settings_values({"enabled": 1, "post_gl_on_manual_issue": 1})
		ensure_gift_card_accounting(COMPANY)

	def deliver_recorded_events(self, card_name: str, webhook_name: str) -> list[dict]:
		events = frappe.get_all(
			"Commera Event",
			filters={"reference_doctype": "Commera Gift Card", "reference_name": card_name},
			fields=["name", "event", "reference_doctype", "reference_name", "data", "creation"],
			order_by="creation asc, name asc",
		)
		posted: list[dict] = []
		with patch("commera.events.webhooks.http_post", return_value=make_response()) as mock_post:
			for row in events:
				event = CommeraEvent(
					id=row.name,
					name=row.event,
					reference_doctype=row.reference_doctype,
					reference_name=row.reference_name,
					data=frappe.parse_json(row.data) or {},
					created_at=row.creation,
				)
				deliver(event)
			for call in mock_post.call_args_list:
				body = call.kwargs["data"]
				headers = call.kwargs["headers"]
				self.assertEqual(headers[SIGNATURE_HEADER], sign(SECRET, body))
				parsed = frappe.parse_json(body)
				self.assertEqual(headers[EVENT_HEADER], parsed["event"])
				self.assertEqual(headers[EVENT_ID_HEADER], parsed["id"])
				posted.append({"body": body, "headers": headers, "payload": parsed})
		logs = get_logs(webhook_name)
		self.assertEqual(len(logs), len(posted))
		return posted

	def test_gift_card_event_group_is_registered_in_catalog_webhooks_and_doctype(self):
		for event_name in GIFT_CARD_WEBHOOK_EVENTS:
			self.assertIn(event_name, WEBHOOK_EVENTS)

		groups = {group["label"]: [item["event"] for item in group["events"]] for group in get_event_groups()}
		self.assertIn("Gift cards", groups)
		self.assertEqual(tuple(groups["Gift cards"]), GIFT_CARD_WEBHOOK_EVENTS)

		options = frappe.get_meta("Commera Webhook Event").get_field("event").options.split("\n")
		for event_name in GIFT_CARD_WEBHOOK_EVENTS:
			self.assertIn(event_name, options)

	def test_lifecycle_webhook_events_emit_after_commit_with_signed_masked_payloads(self):
		webhook = make_webhook(list(GIFT_CARD_WEBHOOK_EVENTS))
		customer = make_customer(name=f"GC Hook Shopper {frappe.generate_hash(length=6)}")
		expiry_initial = add_days(today(), 30)
		expiry_extended = add_days(today(), 60)

		enqueue_calls: list[dict] = []
		real_enqueue = frappe.enqueue

		def capture_enqueue(*args, **kwargs):
			enqueue_calls.append({"args": args, "kwargs": kwargs})
			return real_enqueue(*args, **kwargs)

		with patch("frappe.enqueue", side_effect=capture_enqueue):
			issued = issue_gift_card(
				100.0,
				customer=customer,
				expires_on=expiry_initial,
				recipient_email="friend@example.com",
				note="Welcome reward",
			)
			card_name = issued["gift_card"]["name"]
			secret_code = issued["code"]
			update_gift_card(card_name, {"expires_on": expiry_extended, "note": "Extended validity"})
			freeze_gift_card(card_name, reason="Reviewing order")
			unfreeze_gift_card(card_name)
			credit_gift_card(card_name, 25.0, note="Support credit")
			debit_gift_card(card_name, 15.0, note="Manual correction")
			disable_gift_card(card_name, reason="Lost by customer")

		delivery_enqueues = [
			call for call in enqueue_calls if call["args"] and call["args"][0] is run_app_deliveries
		]
		self.assertTrue(delivery_enqueues)
		for call in delivery_enqueues:
			self.assertTrue(call["kwargs"].get("enqueue_after_commit"))

		posted = self.deliver_recorded_events(card_name, webhook.name)
		event_names = [item["payload"]["event"] for item in posted]
		self.assertEqual(
			event_names,
			[
				"gift_card_issued",
				"gift_card_updated",
				"gift_card_updated",
				"gift_card_updated",
				"gift_card_credited",
				"gift_card_debited",
				"gift_card_disabled",
			],
		)

		issued_data = posted[0]["payload"]["data"]
		self.assertEqual(issued_data["gift_card"], card_name)
		self.assertEqual(issued_data["masked_code"], issued["gift_card"]["masked_code"])
		self.assertEqual(issued_data["last_characters"], issued["gift_card"]["last_characters"])
		self.assertEqual(issued_data["status"], "Active")
		self.assertEqual(issued_data["source"], "Manual")
		self.assertEqual(issued_data["initial_value"], 100.0)
		self.assertEqual(issued_data["balance"], 100.0)
		self.assertEqual(issued_data["customer"], customer)
		self.assertEqual(issued_data["expires_on"], str(expiry_initial))
		self.assertEqual(issued_data["recipient_email"], "friend@example.com")

		self.assertEqual(posted[1]["payload"]["data"]["expires_on"], str(expiry_extended))
		self.assertEqual(posted[2]["payload"]["data"]["status"], "Frozen")
		self.assertEqual(posted[2]["payload"]["data"]["reason"], "Reviewing order")
		self.assertEqual(posted[3]["payload"]["data"]["status"], "Active")

		credited_data = posted[4]["payload"]["data"]
		self.assertEqual(credited_data["amount"], 25.0)
		self.assertEqual(credited_data["balance_after"], 125.0)
		self.assertEqual(credited_data["reason"], "Credit")
		self.assertEqual(credited_data["note"], "Support credit")
		self.assertTrue(credited_data["transaction"])

		debited_data = posted[5]["payload"]["data"]
		self.assertEqual(debited_data["amount"], 15.0)
		self.assertEqual(debited_data["balance_after"], 110.0)
		self.assertEqual(debited_data["note"], "Manual correction")
		self.assertTrue(debited_data["transaction"])

		disabled_data = posted[6]["payload"]["data"]
		self.assertEqual(disabled_data["status"], "Disabled")
		self.assertEqual(disabled_data["remaining_balance"], 110.0)
		self.assertEqual(disabled_data["reason"], "Lost by customer")

		logs = get_logs(webhook.name)
		event_rows = frappe.get_all("Commera Event", filters={"reference_name": card_name}, pluck="data")
		assert_no_gift_card_secrets(
			self,
			card_name,
			[*(item["body"] for item in posted), *(log.body for log in logs), *event_rows],
			[item["payload"]["data"] for item in posted],
			plaintext_code=secret_code,
		)

	def test_scheduled_gift_card_fires_issued_on_activation_and_expired_on_expiry_job(self):
		webhook = make_webhook(["gift_card_issued", "gift_card_expired"])
		future_send = add_to_date(now_utc(), hours=2)
		scheduled = issue_gift_card(
			75.0,
			send_to_recipient=1,
			recipient_name="Sam",
			recipient_email="sam@example.com",
			send_on=add_days(today(), 1),
			scheduled_send_at=future_send,
			expires_on=add_days(today(), 5),
		)
		card_name = scheduled["gift_card"]["name"]
		secret_code = scheduled["code"]

		# Scheduled card must NOT fire gift_card_issued before activation.
		self.assertFalse(
			frappe.db.exists("Commera Event", {"reference_name": card_name, "event": "gift_card_issued"})
		)

		activated = activate_scheduled_gift_cards(as_of=add_to_date(future_send, minutes=5))
		self.assertIn(card_name, activated)

		expired = expire_overdue_gift_cards(as_of_date=add_days(today(), 6))
		self.assertIn(card_name, expired)

		posted = self.deliver_recorded_events(card_name, webhook.name)
		self.assertEqual(
			[item["payload"]["event"] for item in posted], ["gift_card_issued", "gift_card_expired"]
		)
		self.assertEqual(posted[0]["payload"]["data"]["status"], "Active")
		self.assertEqual(posted[0]["payload"]["data"]["recipient_email"], "sam@example.com")
		self.assertEqual(posted[1]["payload"]["data"]["status"], "Expired")
		self.assertEqual(posted[1]["payload"]["data"]["remaining_balance"], 75.0)
		self.assertEqual(posted[1]["payload"]["data"]["expires_on"], str(add_days(today(), 5)))

		logs = get_logs(webhook.name)
		assert_no_gift_card_secrets(
			self,
			card_name,
			[*(item["body"] for item in posted), *(log.body for log in logs)],
			[item["payload"]["data"] for item in posted],
			plaintext_code=secret_code,
		)


class TestGiftCardCheckoutAndRefundWebhooks(GiftCardCheckoutBase):
	def setUp(self):
		super().setUp()
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.flags.mute_emails = True
		reset_webhooks(self)
		frappe.db.after_commit.reset()

	def deliver_events_for_card(self, card_name: str, webhook_name: str) -> list[dict]:
		events = frappe.get_all(
			"Commera Event",
			filters={"reference_doctype": "Commera Gift Card", "reference_name": card_name},
			fields=["name", "event", "reference_doctype", "reference_name", "data", "creation"],
			order_by="creation asc, name asc",
		)
		posted: list[dict] = []
		with patch("commera.events.webhooks.http_post", return_value=make_response()) as mock_post:
			for row in events:
				event = CommeraEvent(
					id=row.name,
					name=row.event,
					reference_doctype=row.reference_doctype,
					reference_name=row.reference_name,
					data=frappe.parse_json(row.data) or {},
					created_at=row.creation,
				)
				deliver(event)
			for call in mock_post.call_args_list:
				body = call.kwargs["data"]
				headers = call.kwargs["headers"]
				self.assertEqual(headers[SIGNATURE_HEADER], sign(SECRET, body))
				posted.append({"body": body, "headers": headers, "payload": frappe.parse_json(body)})
		logs = frappe.get_all(
			"Commera Webhook Log",
			filters={"webhook": webhook_name, "reference_name": card_name},
			fields=["*"],
			order_by="creation asc",
		)
		self.assertEqual(len(logs), len(posted))
		return posted

	def test_full_and_split_tender_redemptions_and_refund_credit_emit_masked_webhooks(self):
		webhook = make_webhook(["gift_card_redeemed", "gift_card_credited"])

		full_card, full_code = self.issue_card(120.0)
		full_order, _ = self.place_split_order(gift_card_codes=[full_code])

		split_card, split_code = self.issue_card(40.0)
		split_order, _ = self.place_split_order(gift_card_codes=[split_code])

		create_order_refund(
			split_order.name,
			gateway_amount=0.0,
			gift_card_allocations=[{"gift_card": split_card, "amount": 25.0}],
		)

		full_posted = self.deliver_events_for_card(full_card, webhook.name)
		self.assertEqual([item["payload"]["event"] for item in full_posted], ["gift_card_redeemed"])
		full_data = full_posted[0]["payload"]["data"]
		self.assertEqual(full_data["gift_card"], full_card)
		self.assertEqual(full_data["amount"], 100.0)
		self.assertEqual(full_data["balance_after"], 20.0)
		self.assertEqual(full_data["sales_order"], full_order.name)
		self.assertTrue(full_data["transaction"])
		assert_no_gift_card_secrets(
			self, full_card, [full_posted[0]["body"]], [full_data], plaintext_code=full_code
		)

		split_posted = self.deliver_events_for_card(split_card, webhook.name)
		self.assertEqual(
			[item["payload"]["event"] for item in split_posted],
			["gift_card_redeemed", "gift_card_credited"],
		)
		redeemed_data = split_posted[0]["payload"]["data"]
		credited_data = split_posted[1]["payload"]["data"]
		self.assertEqual(redeemed_data["amount"], 40.0)
		self.assertEqual(redeemed_data["balance_after"], 0.0)
		self.assertEqual(redeemed_data["sales_order"], split_order.name)
		self.assertEqual(credited_data["amount"], 25.0)
		self.assertEqual(credited_data["balance_after"], 25.0)
		self.assertEqual(credited_data["reason"], "Refund")
		self.assertEqual(credited_data["sales_order"], split_order.name)
		assert_no_gift_card_secrets(
			self,
			split_card,
			[item["body"] for item in split_posted],
			[redeemed_data, credited_data],
			plaintext_code=split_code,
		)

	def test_refunding_purchased_gift_card_order_emits_gift_card_disabled_webhook(self):
		webhook = make_webhook(["gift_card_issued", "gift_card_disabled"])
		product = create_gift_card_product(
			title=f"ZZ Webhook GC {frappe.generate_hash(length=5)}",
			denominations=[100],
			publish=1,
		)
		variant_item = product["variants"][0]["item_code"]
		order, _ = self.place_split_order(item_code=variant_item, qty=1, gift_card_codes=[])
		card_name = frappe.db.get_value(
			"Commera Gift Card", {"sales_order": order.name, "source": "Purchased"}, "name"
		)
		self.assertTrue(card_name)

		stub_stripe = StubStripeClient()
		with (
			patch(
				"bwh_payments_core.connectors.stripe.gateway.StripeGateway.get_client",
				return_value=stub_stripe,
			),
			patch.object(frappe.db, "commit"),
		):
			create_order_refund(order.name, amount=100.0)

		posted = self.deliver_events_for_card(card_name, webhook.name)
		self.assertEqual(
			[item["payload"]["event"] for item in posted],
			["gift_card_issued", "gift_card_disabled"],
		)
		disabled_data = posted[1]["payload"]["data"]
		self.assertEqual(disabled_data["gift_card"], card_name)
		self.assertEqual(disabled_data["sales_order"], order.name)
		self.assertEqual(disabled_data["remaining_balance"], 100.0)
		self.assertEqual(disabled_data["reason"], "Purchase order refunded")
		assert_no_gift_card_secrets(
			self,
			card_name,
			[item["body"] for item in posted],
			[item["payload"]["data"] for item in posted],
		)


class TestGiftCardAutomationEvents(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_fiscal_year()

	def setUp(self):
		super().setUp()
		self.created_flows: list[str] = []
		self.addCleanup(self.cleanup_flows)
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.set_user("Administrator")
		frappe.flags.mute_emails = True
		reset_webhooks(self)
		save_gift_card_settings_values({"enabled": 1, "post_gl_on_manual_issue": 1})
		ensure_gift_card_accounting(COMPANY)

	def cleanup_flows(self):
		frappe.set_user("Administrator")
		for flow_name in self.created_flows:
			if frappe.db.exists("Automation Flow", flow_name):
				frappe.delete_doc("Automation Flow", flow_name, force=True, ignore_permissions=True)

	def make_gift_card_event_flow(self, event_name: str, *, title_prefix: str = "GC Event Flow"):
		flow = frappe.get_doc(
			{
				"doctype": "Automation Flow",
				"title": f"{title_prefix} {frappe.generate_hash(length=6)}",
				"document_type": "Commera Gift Card",
				"trigger_type": "Custom Event",
				"custom_event": event_name,
				"enabled": 1,
				"run_as": "Automation User",
				"automation_user": "Administrator",
				"actions": [
					{
						"idx": 1,
						"step_key": "notify_admin",
						"step_type": "Action",
						"action_type": "SendNotification",
						"target": "trigger",
						"params": frappe.as_json(
							{
								"channel": "Email",
								"recipients": ["Administrator"],
								"subject": "Gift card event {{ doc.name }}",
								"message": "Status {{ doc.status }} balance {{ doc.balance }}",
							}
						),
					}
				],
			}
		).insert(ignore_permissions=True)
		self.created_flows.append(flow.name)
		return flow

	def test_gift_card_automation_events_are_registered(self):
		events = {row["value"]: row for row in registered_events("Commera Gift Card")}
		for event_name in (
			"commera.gift_card_issued",
			"commera.gift_card_redeemed",
			"commera.gift_card_expired",
		):
			self.assertIn(event_name, events)
			self.assertEqual(events[event_name]["subject_doctypes"], ["Commera Gift Card"])
			correlation_values = [opt["value"] for opt in events[event_name]["correlation_options"]]
			self.assertIn("{{ doc.name }}", correlation_values)
			self.assertIn("{{ doc.customer }}", correlation_values)

	def test_issued_redeemed_and_expired_events_trigger_flows_with_masked_payloads(self):
		issued_flow = self.make_gift_card_event_flow("commera.gift_card_issued", title_prefix="GC Issued")
		redeemed_flow = self.make_gift_card_event_flow(
			"commera.gift_card_redeemed", title_prefix="GC Redeemed"
		)
		expired_flow = self.make_gift_card_event_flow("commera.gift_card_expired", title_prefix="GC Expired")
		customer = make_customer(name=f"GC Auto Event {frappe.generate_hash(length=6)}")

		issued = issue_gift_card(
			80.0,
			customer=customer,
			expires_on=add_days(today(), 2),
			recipient_email="reward@example.com",
		)
		card_name = issued["gift_card"]["name"]
		secret_code = issued["code"]

		debit_gift_card(card_name, 30.0, transaction_type="Redeem", note="Redeemed in test")
		expire_overdue_gift_cards(as_of_date=add_days(today(), 5))

		for flow, expected_event in (
			(issued_flow, "commera.gift_card_issued"),
			(redeemed_flow, "commera.gift_card_redeemed"),
			(expired_flow, "commera.gift_card_expired"),
		):
			rows = frappe.get_all(
				"Automation Trigger Queue",
				filters={"automation": flow.name, "ref_doctype": "Commera Gift Card", "ref_name": card_name},
				fields=["name", "event_payload"],
			)
			self.assertEqual(len(rows), 1, f"Expected 1 queued run for {expected_event}")
			payload = frappe.parse_json(rows[0].event_payload) or {}
			self.assertEqual(payload.get("gift_card"), card_name)
			self.assertEqual(payload.get("masked_code"), issued["gift_card"]["masked_code"])
			self.assertEqual(payload.get("customer"), customer)
			assert_no_gift_card_secrets(
				self,
				card_name,
				[rows[0].event_payload],
				[payload],
				plaintext_code=secret_code,
			)
			runner.execute_automation(rows[0].name)
			run_status = frappe.db.get_value(
				"Automation Run",
				{"automation": flow.name, "reference_name": card_name},
				"status",
			)
			self.assertEqual(run_status, "Success")

		card_doc = frappe.get_doc("Commera Gift Card", card_name)
		self.assertEqual(resolve_one(card_doc, "customer"), {"doctype": "Customer", "name": customer})

	def test_gift_card_event_bridge_isolates_automation_errors(self):
		self.make_gift_card_event_flow("commera.gift_card_issued", title_prefix="GC Fail Isolated")
		with patch("frappe.automation_engine.emit", side_effect=RuntimeError("boom")) as mock_emit:
			issued = issue_gift_card(50.0)
		mock_emit.assert_called_once()
		self.assertTrue(frappe.db.exists("Commera Gift Card", issued["gift_card"]["name"]))

	def test_customer_correlation_matches_waiting_subscription_on_gift_card_redeemed(self):
		customer = make_customer(name=f"GC Corr Shopper {frappe.generate_hash(length=6)}")
		issued = issue_gift_card(100.0, customer=customer, purchaser_email="corr@example.com")
		card_name = issued["gift_card"]["name"]

		wait_flow = frappe.get_doc(
			{
				"doctype": "Automation Flow",
				"title": f"Wait GC Redeem {frappe.generate_hash(length=6)}",
				"document_type": "Commera Gift Card",
				"trigger_type": "Custom Event",
				"custom_event": "commera.gift_card_issued",
				"enabled": 1,
				"run_as": "Automation User",
				"automation_user": "Administrator",
				"actions": [
					{
						"idx": 1,
						"step_key": "wait_for_redeem",
						"step_type": "WaitForEvent",
						"target": "trigger",
						"params": frappe.as_json(
							{
								"event_name": "commera.gift_card_redeemed",
								"correlation_key": "{{ doc.customer }}",
								"timeout_value": 7,
								"timeout_unit": "Days",
							}
						),
					}
				],
			}
		).insert(ignore_permissions=True)
		self.created_flows.append(wait_flow.name)

		second = issue_gift_card(60.0, customer=customer, purchaser_email="corr@example.com")
		second_card = second["gift_card"]["name"]
		queue_name = frappe.db.get_value(
			"Automation Trigger Queue", {"automation": wait_flow.name, "ref_name": second_card}, "name"
		)
		self.assertTrue(queue_name)
		runner.execute_automation(queue_name)

		sub = frappe.db.get_value(
			"Automation Event Subscription",
			{"event_name": "commera.gift_card_redeemed", "correlation_key": customer, "status": "Waiting"},
			"name",
		)
		self.assertTrue(sub)

		debit_gift_card(card_name, 20.0, transaction_type="Redeem", note="Correlated redemption")
		self.assertEqual(
			frappe.db.get_value("Automation Event Subscription", sub, "status"),
			"Matched",
		)

		card_doc = frappe.get_doc("Commera Gift Card", card_name)
		email_result = SendStoreEmail().execute(
			card_doc, {"subject": "Balance update", "message": "Remaining: {{ doc.balance }}"}, {}
		)
		self.assertEqual(email_result["status"], "Sent")
		self.assertEqual(email_result["recipient"], "corr@example.com")


class TestIssueGiftCardAutomationAction(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_fiscal_year()

	def setUp(self):
		super().setUp()
		self.created_flows: list[str] = []
		self.addCleanup(self.cleanup_flows)
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(
			frappe.clear_document_cache, "Commera Gift Card Settings", "Commera Gift Card Settings"
		)
		self.addCleanup(setattr, frappe.flags, "mute_emails", frappe.flags.mute_emails)
		frappe.set_user("Administrator")
		frappe.flags.mute_emails = True
		add_commera_roles()
		seed_customer_emails()
		reset_webhooks(self)
		save_gift_card_settings_values(
			{
				"enabled": 1,
				"post_gl_on_manual_issue": 1,
				"default_expiry_policy": "After Duration",
				"default_expiry_value": 90,
				"default_expiry_unit": "Days",
			}
		)
		ensure_gift_card_accounting(COMPANY)
		self.item_code = make_item()
		self.store_currency = get_store_currency(COMPANY)

	def cleanup_flows(self):
		frappe.set_user("Administrator")
		for flow_name in self.created_flows:
			if frappe.db.exists("Automation Flow", flow_name):
				frappe.delete_doc("Automation Flow", flow_name, force=True, ignore_permissions=True)

	def make_order(self, email: str, *, rate: float = 500.0):
		customer = make_customer(name=f"GC Flow Buyer {frappe.generate_hash(length=6)}")
		order = make_webshop_order(customer, self.item_code, rate=rate, submit=True)
		frappe.db.set_value("Sales Order", order.name, "contact_email", email, update_modified=False)
		order.reload()
		return customer, order

	def test_issue_gift_card_action_registration_validation_permissions_and_trial(self):
		action = get_action("IssueGiftCard")
		self.assertEqual(action.action_type, "IssueGiftCard")
		self.assertEqual(action.output_doctype({}), "Commera Gift Card")
		self.assertEqual(
			set(action.output_schema),
			{"gift_card", "masked_code", "balance", "currency", "expires_on"},
		)

		for bad_params in (
			{"initial_value": 0},
			{"initial_value": -10},
			{"initial_value": 50, "expiry_days": -1},
			{"initial_value": 50, "currency": "ZZZ_NO_SUCH_CURRENCY"},
			{"initial_value": 50, "customer": "ZZZ_NO_SUCH_CUSTOMER"},
			{"initial_value": 50, "recipient_email": "not-an-email"},
		):
			with self.subTest(bad_params=bad_params), self.assertRaises(AutomationParamError):
				action.validate(bad_params, "Sales Order")

		action.validate({"initial_value": 50, "expiry_days": 30, "send_email": 1}, "Sales Order")

		admin_user = make_staff_user(COMMERA_ADMIN)
		website_user = make_staff_user("Website Manager")
		self.assertTrue(action.permitted("Sales Order", admin_user))
		self.assertFalse(action.permitted("Sales Order", website_user))
		with self.assertRaises(AutomationParamError):
			action.check_permission({"initial_value": 50}, "Sales Order", website_user)

		_, order = self.make_order("gc-trial@example.com")
		with self.set_user(website_user), self.assertRaises(frappe.PermissionError):
			action.execute(order, {"initial_value": 50}, {})

		cards_before = frappe.db.count("Commera Gift Card")
		frappe.flags.in_automation_trial = True
		try:
			trial = action.execute(order, {"initial_value": 50, "expiry_days": 45, "send_email": 1}, {})
		finally:
			frappe.flags.in_automation_trial = False
		self.assertEqual(frappe.db.count("Commera Gift Card"), cards_before)
		self.assertEqual(trial["balance"], 50.0)
		self.assertEqual(trial["currency"], self.store_currency)
		self.assertEqual(trial["expires_on"], str(add_days(today(), 45)))
		self.assertNotIn("code", trial)

	def test_issue_gift_card_runs_end_to_end_in_automation_flow_with_gl_email_and_masked_logs(self):
		customer, order = self.make_order("gc-buyer@example.com", rate=600.0)
		flow = frappe.get_doc(
			{
				"doctype": "Automation Flow",
				"title": f"Reward VIP Order {frappe.generate_hash(length=6)}",
				"document_type": "Sales Order",
				"trigger_type": "Custom Event",
				"custom_event": "commera.order_paid",
				"enabled": 1,
				"run_as": "Automation User",
				"automation_user": "Administrator",
				"actions": [
					{
						"idx": 1,
						"step_key": "issue_reward_card",
						"step_type": "Action",
						"action_type": "IssueGiftCard",
						"target": "trigger",
						"params": frappe.as_json(
							{
								"initial_value": 45,
								"recipient_email": "lucky@example.com",
								"recipient_name": "Lucky Friend",
								"recipient_message": "Thanks for order {{ doc.name }}!",
								"expiry_days": 30,
								"send_email": 1,
								"note": "Reward for {{ doc.name }}",
							}
						),
					}
				],
			}
		).insert(ignore_permissions=True)
		self.created_flows.append(flow.name)

		gl_before = get_gift_card_liability_gl_balance(COMPANY)
		webhook = make_webhook(["gift_card_issued"])
		fire_event("order_paid", "Sales Order", order.name)
		queue_name = frappe.db.get_value(
			"Automation Trigger Queue", {"automation": flow.name, "ref_name": order.name}, "name"
		)
		self.assertTrue(queue_name)

		runner.execute_automation(queue_name)

		run_name = frappe.db.get_value(
			"Automation Run", {"automation": flow.name, "reference_name": order.name}, "name"
		)
		run = frappe.get_doc("Automation Run", run_name)
		self.assertEqual(run.status, "Success")

		step = run.steps[0]
		output = frappe.parse_json(step.output) or {}
		card_name = output["gift_card"]
		self.assertTrue(frappe.db.exists("Commera Gift Card", card_name))

		event_row = frappe.db.get_value(
			"Commera Event",
			{
				"event": "gift_card_issued",
				"reference_doctype": "Commera Gift Card",
				"reference_name": card_name,
			},
			["name", "data", "creation"],
			as_dict=True,
		)
		self.assertTrue(event_row)
		with patch("commera.events.webhooks.http_post", return_value=make_response()) as mock_post:
			deliver(
				CommeraEvent(
					id=event_row.name,
					name="gift_card_issued",
					reference_doctype="Commera Gift Card",
					reference_name=card_name,
					data=frappe.parse_json(event_row.data) or {},
					created_at=event_row.creation,
				)
			)
		self.assertEqual(mock_post.call_count, 1)
		webhook_body = mock_post.call_args.kwargs["data"]
		webhook_payload = frappe.parse_json(webhook_body)
		self.assertEqual(webhook_payload["data"]["source"], "Automation")
		self.assertEqual(len(get_logs(webhook.name)), 1)
		assert_no_gift_card_secrets(self, card_name, [webhook_body], [webhook_payload["data"]])

		card = frappe.get_doc("Commera Gift Card", card_name)
		self.assertEqual(card.source, "Automation")
		self.assertEqual(card.status, "Active")
		self.assertEqual(flt(card.initial_value, 2), 45.0)
		self.assertEqual(flt(card.balance, 2), 45.0)
		self.assertEqual(card.currency, self.store_currency)
		self.assertEqual(card.customer, customer)
		self.assertEqual(card.recipient_email, "lucky@example.com")
		self.assertEqual(card.recipient_name, "Lucky Friend")
		self.assertEqual(card.recipient_message, f"Thanks for order {order.name}!")
		self.assertEqual(str(card.expires_on), str(add_days(today(), 30)))
		self.assertEqual(card.note, f"Reward for {order.name}")
		self.assertTrue(card.issue_journal_entry)
		self.assertIsNotNone(card.notification_sent_at)

		gl_after = get_gift_card_liability_gl_balance(COMPANY)
		self.assertEqual(flt(gl_after - gl_before, 2), 45.0)

		queued_emails = frappe.get_all(
			"Email Queue",
			filters={"reference_doctype": "Commera Gift Card", "reference_name": card_name},
			pluck="name",
		)
		self.assertEqual(len(queued_emails), 1)
		recipients = frappe.get_all(
			"Email Queue Recipient", filters={"parent": queued_emails[0]}, pluck="recipient"
		)
		self.assertEqual(recipients, ["lucky@example.com"])

		self.assertEqual(
			set(output),
			{"detail", "gift_card", "masked_code", "balance", "currency", "expires_on"},
		)
		assert_no_gift_card_secrets(
			self,
			card_name,
			[step.output or "", step.detail or "", run.run_state or ""],
			[output],
		)

	def test_issue_gift_card_defaults_expiry_from_store_settings_and_respects_send_email_flag(self):
		action = get_action("IssueGiftCard")
		customer, order = self.make_order("gc-default-exp@example.com", rate=300.0)

		silent = action.execute(order, {"initial_value": 20, "send_email": 0}, {})
		silent_card = frappe.get_doc("Commera Gift Card", silent["gift_card"])
		self.assertEqual(silent_card.source, "Automation")
		self.assertEqual(silent_card.customer, customer)
		self.assertEqual(str(silent_card.expires_on), str(add_days(today(), 90)))
		self.assertFalse(
			frappe.db.exists(
				"Email Queue",
				{"reference_doctype": "Commera Gift Card", "reference_name": silent_card.name},
			)
		)

		emailed = action.execute(order, {"initial_value": 25, "send_email": 1}, {})
		emailed_card = frappe.get_doc("Commera Gift Card", emailed["gift_card"])
		self.assertIsNotNone(emailed_card.notification_sent_at)
		queued = frappe.get_all(
			"Email Queue",
			filters={"reference_doctype": "Commera Gift Card", "reference_name": emailed_card.name},
			pluck="name",
		)
		self.assertEqual(len(queued), 1)
		self.assertEqual(
			frappe.get_all("Email Queue Recipient", filters={"parent": queued[0]}, pluck="recipient"),
			["gc-default-exp@example.com"],
		)

		admin_user = make_staff_user(COMMERA_ADMIN)
		with self.set_user(admin_user):
			as_admin = action.execute(order, {"initial_value": 15, "send_email": 0}, {})
		self.assertEqual(
			frappe.db.get_value("Commera Gift Card", as_admin["gift_card"], "source"), "Automation"
		)
		self.assertTrue(
			frappe.db.get_value("Commera Gift Card", as_admin["gift_card"], "issue_journal_entry")
		)
