from unittest.mock import patch

import frappe
import requests
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime

from commera.api.admin.mobile import (
	MAX_DEVICES_PER_USER,
	register_device_token,
	unregister_device_token,
)
from commera.events import push
from commera.events.catalog_events import fire_low_stock
from commera.events.delivery import RETRY_DELAYS_IN_MINUTES
from commera.events.outbox import get_event_handlers
from commera.orders.confirmation import get_handlers
from commera.patches import remove_push_devices_without_access
from commera.platform.roles import COMMERA_USER, add_commera_roles
from commera.sdk.events import CommeraEvent

STAFF = "zz-push-staff@example.com"
OUTSIDER = "zz-push-outsider@example.com"
SITE = "shop.example.test"


class TestPush(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.db.delete(push.DEVICE_DOCTYPE)
		frappe.db.delete(push.LOG_DOCTYPE)
		add_commera_roles()
		create_user(STAFF, COMMERA_USER)
		create_user(OUTSIDER, "Purchase User")
		frappe.db.set_value("User", STAFF, "enabled", 1)
		# A rolled-back test can leave the staff user's roles cached as they were before the rollback.
		frappe.clear_cache(user=STAFF)
		self.enterContext(patch("commera.events.push.is_cloud_on", return_value=True))
		self.enterContext(patch("commera.events.push.get_store_name", return_value="Acme"))
		self.cloud = self.enterContext(patch("commera.events.push.call_cloud", side_effect=self.reply))
		# send commits each batch's logs, which would commit the test's fixtures with them.
		self.commit = self.enterContext(patch.object(frappe.db, "commit"))
		self.statuses = {}

	def reply(self, path, data):
		return {
			"results": [
				{"token": token, "status": self.statuses.get(token, "sent"), "error": ""}
				for token in data["tokens"]
			]
		}

	def register(self, token: str, user: str = STAFF, **values):
		frappe.set_user(user)
		register_device_token(token=token, platform="android", **values)
		frappe.set_user("Administrator")

	def send(self, name="order_placed", doctype="Sales Order", reference="ZZ-SO-1", data=None):
		push.send(
			CommeraEvent(
				id=f"{name}-zz",
				name=name,
				reference_doctype=doctype,
				reference_name=reference,
				data=data or {"grand_total": 1299, "currency": "INR"},
				created_at=now_datetime(),
			)
		)

	def fire_low_stock(self, stock_qty: float, unlimited: int = 0) -> list[dict]:
		stock = {"stock_qty": stock_qty, "in_stock": int(stock_qty > 0), "unlimited": unlimited}
		with (
			patch("commera.events.catalog_events.frappe.get_all", return_value=["ZZ-ITEM"]),
			patch("commera.events.catalog_events.get_low_stock_levels", return_value={"ZZ-ITEM": 5}),
			patch("commera.events.catalog_events.get_ecommerce_warehouse", return_value="ZZ-WH"),
			patch("commera.events.catalog_events.get_available_stocks", return_value={"ZZ-ITEM": stock}),
			patch("commera.events.catalog_events.fire_event") as fire_event,
		):
			fire_low_stock("ZZ-SO-1")
		return fire_event.call_args_list

	def send_and_retry_later(self):
		with self.assertRaises(push.PushDeliveryError):
			self.send()

	def sent_tokens(self) -> list[str]:
		return sorted(self.cloud.call_args.args[1]["tokens"])

	def get_statuses(self) -> list[tuple]:
		return [
			(log.status, log.attempts)
			for log in frappe.get_all(push.LOG_DOCTYPE, fields=["status", "attempts"])
		]

	def test_a_new_order_reaches_every_phone_and_names_the_store(self):
		self.register("one")
		self.register("two")

		self.send()

		path, message = self.cloud.call_args.args
		self.assertEqual(path, "/v1/push/send")
		self.assertEqual(self.sent_tokens(), ["one", "two"])
		self.assertIn("Acme", message["title"])
		self.assertIn("ZZ-SO-1", message["body"])
		self.assertIn("1,299", message["body"])
		self.assertEqual(message["tag"], "ZZ-SO-1")
		self.assertEqual(message["data"], {"event": "order_placed", "sales_order": "ZZ-SO-1"})
		self.assertCountEqual(self.get_statuses(), [("Sent", 1), ("Sent", 1)])

	def get_tokens(self, user: str = STAFF) -> list[str]:
		return frappe.get_all(push.DEVICE_DOCTYPE, filters={"user": user}, pluck="token", order_by="token")

	def test_a_phone_is_forgotten_when_its_owner_loses_access(self):
		def remove_role():
			frappe.get_doc("User", STAFF).remove_roles(COMMERA_USER)

		def disable():
			frappe.get_doc("User", STAFF).update({"enabled": 0}).save(ignore_permissions=True)

		def delete():
			frappe.delete_doc("User", STAFF, force=True)

		for end_access in (remove_role, disable, delete):
			with self.subTest(end_access.__name__):
				create_user(STAFF, COMMERA_USER)
				frappe.get_doc("User", STAFF).update({"enabled": 1}).add_roles(COMMERA_USER)
				self.register("one")
				frappe.get_doc("User", STAFF).add_roles("Stock User")
				self.assertEqual(self.get_tokens(), ["one"])

				end_access()

				self.assertEqual(self.get_tokens(), [])

	def test_the_patch_forgets_phones_of_people_without_access(self):
		self.register("one")
		self.register("two")
		frappe.db.set_value(push.DEVICE_DOCTYPE, {"token": "two"}, "user", OUTSIDER)

		remove_push_devices_without_access.execute()

		self.assertEqual(self.get_tokens(), ["one"])
		self.assertEqual(self.get_tokens(OUTSIDER), [])

	def test_a_person_keeps_only_their_latest_phones(self):
		for number in range(MAX_DEVICES_PER_USER + 1):
			self.register(f"phone-{number:02}")
		self.register("phone-01")
		self.register("phone-99")

		tokens = self.get_tokens()

		self.assertEqual(len(tokens), MAX_DEVICES_PER_USER)
		self.assertEqual((tokens[0], tokens[1], tokens[-1]), ("phone-01", "phone-03", "phone-99"))

	def test_an_order_names_its_products(self):
		self.register("one")
		for event, item_names, label in (
			("order_placed", ["Blue T-shirt"], "Blue T-shirt ·"),
			("order_cancelled", ["Blue T-shirt", "Cap", "Mug"], "Blue T-shirt + 2 more ·"),
			("order_returned", ["Blue T-shirt", "Cap"], "ZZ-SO-1 ·"),
		):
			with self.subTest(event=event):
				frappe.db.delete("Sales Order Item", {"parent": "ZZ-SO-1"})
				for idx, item_name in enumerate(item_names, 1):
					row = {
						"doctype": "Sales Order Item",
						"parent": "ZZ-SO-1",
						"item_name": item_name,
						"idx": idx,
					}
					frappe.get_doc(row).db_insert()
				self.send(event)
				self.assertTrue(self.cloud.call_args.args[1]["body"].startswith(label))

	def test_an_order_shows_the_photo_of_its_first_product(self):
		self.register("one")
		frappe.get_doc(
			{"doctype": "Sales Order Item", "parent": "ZZ-SO-1", "item_code": "ZZ-ITEM", "idx": 1}
		).db_insert()
		for event, photo, is_shown in (
			("order_placed", "/files/zz-shirt.jpg", True),
			("order_placed", "/private/files/zz-shirt.jpg", False),
			("order_placed", None, False),
			("order_returned", "/files/zz-shirt.jpg", False),
		):
			with (
				self.subTest(event=event, photo=photo),
				patch("commera.catalog.images.get_item_images", return_value={"ZZ-ITEM": photo}),
			):
				frappe.db.delete(push.LOG_DOCTYPE)
				self.send(event)
				image = self.cloud.call_args.args[1].get("image")
				self.assertEqual(bool(image), is_shown)
				if is_shown:
					self.assertTrue(image.startswith("http"))
					self.assertIn("zz-shirt.jpg", image)

	def test_a_cancelled_or_returned_order_is_notified(self):
		self.register("one")
		for event, title in (("order_cancelled", "Order cancelled"), ("order_returned", "Return received")):
			self.send(event)
			message = self.cloud.call_args.args[1]
			self.assertIn(title, message["title"])
			self.assertEqual(message["data"]["sales_order"], "ZZ-SO-1")

	def test_low_and_sold_out_stock_go_to_phones_that_want_them(self):
		self.register("one", preferences={"new_orders": False, "low_stock": True})
		self.register("two", preferences={"new_orders": True, "low_stock": False})
		for qty, title in ((3, "Low stock"), (0, "Out of stock")):
			frappe.db.delete(push.LOG_DOCTYPE)
			self.send("stock_low", "Item", "ZZ-ITEM", {"available_qty": qty})
			message = self.cloud.call_args.args[1]
			self.assertEqual(self.sent_tokens(), ["one"])
			self.assertIn(title, message["title"])
			self.assertIn(f"{qty} left", message["body"])
			self.assertNotIn("sales_order", message["data"])

	def test_only_low_items_of_an_order_fire_low_stock(self):
		self.assertEqual(self.fire_low_stock(6), [])
		self.assertEqual(self.fire_low_stock(0, unlimited=1), [])

		low, sold_out = self.fire_low_stock(5)[0], self.fire_low_stock(0)[0]
		self.assertEqual(low.args, ("stock_low", "Item", "ZZ-ITEM"))
		self.assertTrue(low.kwargs["key"].startswith("low-"))
		self.assertTrue(sold_out.kwargs["key"].startswith("out-"))

	def test_stock_is_checked_when_an_order_is_confirmed(self):
		with patch("commera.events.push.frappe.enqueue") as enqueue:
			push.schedule_low_stock_check("ZZ-SO-1")
			enqueue.assert_not_called()

			self.register("one")
			push.schedule_low_stock_check("ZZ-SO-1")
			enqueue.assert_called_once_with(fire_low_stock, sales_order="ZZ-SO-1", enqueue_after_commit=True)
		self.assertIn("commera.events.push.schedule_low_stock_check", get_handlers())

	def test_a_retry_only_reaches_the_phones_that_failed(self):
		self.register("one")
		self.register("two")
		self.statuses = {"two": "retry"}
		self.send_and_retry_later()
		self.assertCountEqual(self.get_statuses(), [("Sent", 1), ("Retrying", 1)])

		self.statuses = {}
		self.send()

		self.assertEqual(self.sent_tokens(), ["two"])
		self.assertCountEqual(self.get_statuses(), [("Sent", 1), ("Sent", 2)])

	def test_an_unreachable_cloud_is_retried_then_marked_failed(self):
		self.register("one")
		self.cloud.side_effect = requests.ConnectionError("refused")

		for _attempt in RETRY_DELAYS_IN_MINUTES:
			self.send_and_retry_later()
		self.assertEqual(self.get_statuses(), [("Retrying", 5)])

		self.send_and_retry_later()
		self.assertEqual(self.get_statuses(), [("Failed", 6)])

	def test_a_dead_phone_is_removed(self):
		self.register("one")
		self.register("gone")
		self.statuses = {"gone": "dead"}

		self.send()

		self.assertEqual(frappe.get_all(push.DEVICE_DOCTYPE, pluck="token"), ["one"])
		self.assertCountEqual(self.get_statuses(), [("Sent", 1), ("Dead", 1)])

	def test_a_refused_message_is_not_retried(self):
		self.register("one")
		self.statuses = {"one": "failed"}

		self.send()

		self.assertEqual(self.get_statuses(), [("Failed", 1)])
		self.assertTrue(frappe.db.exists(push.DEVICE_DOCTYPE, {"token": "one"}))

	def test_more_phones_than_one_call_allows_are_split(self):
		self.register("one")
		self.register("two")
		with patch("commera.events.push.TOKENS_PER_CALL", 1):
			self.send()
		self.assertEqual(self.cloud.call_count, 2)

	def test_a_malformed_reply_retries_its_batch_and_keeps_the_logs_already_sent(self):
		self.register("one")
		self.register("two")
		malformed_replies = (
			{"results": []},
			{"results": [{"token": "two"}]},
			{"results": [{"status": "unknown"}]},
			{"results": None},
			{},
		)
		for malformed in malformed_replies:
			with self.subTest(malformed=malformed):
				frappe.db.delete(push.LOG_DOCTYPE)
				self.commit.reset_mock()
				self.cloud.reset_mock()

				def reply_then_break(path, data, malformed=malformed):
					return self.reply(path, data) if self.cloud.call_count == 1 else malformed

				self.cloud.side_effect = reply_then_break
				with patch("commera.events.push.TOKENS_PER_CALL", 1):
					self.send_and_retry_later()

				self.assertCountEqual(self.get_statuses(), [("Sent", 1), ("Retrying", 1)])
				self.assertEqual(self.commit.call_count, 2, "each batch commits its own logs")

	def test_staff_who_lost_access_get_nothing(self):
		self.register("one")
		frappe.get_doc("User", STAFF).remove_roles(COMMERA_USER)
		self.send()
		self.cloud.assert_not_called()

	def test_a_disabled_user_gets_nothing(self):
		self.register("one")
		frappe.db.set_value("User", STAFF, "enabled", 0)
		frappe.clear_document_cache("User", STAFF)
		self.send()
		self.cloud.assert_not_called()

	def test_a_phone_with_new_orders_off_gets_nothing(self):
		self.register("one", preferences={"new_orders": False, "low_stock": True})
		self.send()
		self.cloud.assert_not_called()

	def test_a_store_without_cloud_sends_nothing(self):
		self.register("one")
		with patch("commera.events.push.is_cloud_on", return_value=False):
			self.send()
		self.cloud.assert_not_called()

	def test_an_order_queues_a_push_only_when_a_phone_is_registered(self):
		self.assertNotIn(push.HANDLER, get_event_handlers("order_placed"))
		self.register("one")
		self.assertIn(push.HANDLER, get_event_handlers("order_placed"))

	def test_registering_again_moves_the_phone_to_the_signed_in_user(self):
		self.register("one")
		self.register("one", user="Administrator", preferences={"new_orders": False})

		devices = frappe.get_all(push.DEVICE_DOCTYPE, fields=["user", "new_orders"])
		self.assertEqual(devices, [{"user": "Administrator", "new_orders": 0}])

	def test_registering_returns_the_site_that_notifications_name(self):
		frappe.db.set_single_value("Commera Cloud Settings", "site", SITE)
		self.assertEqual(register_device_token("one", "android")["site"], SITE)

	def test_only_app_users_can_register(self):
		with self.assertRaises(frappe.PermissionError):
			self.register("one", user=OUTSIDER)

	def test_signing_out_removes_only_your_own_phone(self):
		self.register("one")
		unregister_device_token("one")
		self.assertTrue(frappe.db.exists(push.DEVICE_DOCTYPE, {"token": "one"}))

		frappe.set_user(STAFF)
		unregister_device_token("one")
		self.assertFalse(frappe.db.exists(push.DEVICE_DOCTYPE, {"token": "one"}))
