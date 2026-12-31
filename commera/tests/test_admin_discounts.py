from unittest.mock import patch

import frappe
from frappe.desk.form.activity import get_activity_timeline
from frappe.utils.data import add_days, today
from frappe.utils.number_format import NumberFormat

from commera.api.admin import discounts as admin_discounts
from commera.discounts.activity import get_code_change_note, get_note_change, parse_number
from commera.discounts.codes import (
	MAX_CODES_IN_REQUEST,
	generate_codes,
	get_code_discount,
	get_code_owner,
)
from commera.tests.test_discount_codes import CAP_RATE, SHIRT_RATE, DiscountCodeTestCase


class TestAdminDiscounts(DiscountCodeTestCase):
	def setUp(self):
		super().setUp()
		sale_price_list = frappe.db.get_single_value("Commera Settings", "sale_price_list")
		self.addCleanup(self.set_sale_price_list, sale_price_list)
		self.set_sale_price_list(self.price_list)

	def set_sale_price_list(self, price_list: str):
		frappe.db.set_single_value("Commera Settings", "sale_price_list", price_list)
		frappe.clear_document_cache("Commera Settings", "Commera Settings")

	def save(self, **values) -> dict:
		draft = {
			"method": "Code",
			"discount_type": "Amount Off Order",
			"value_type": "Percentage",
			"value": 10,
			"code": f"zz{frappe.generate_hash(length=6)}",
			**values,
		}
		return admin_discounts.save_discount(draft)

	def test_a_code_discount_is_created_with_its_code_as_title(self):
		saved = self.save(code="zz-welcome")

		self.assertEqual(
			(saved["code"], saved["title"], saved["status"]), ("ZZ-WELCOME", "ZZ-WELCOME", "Active")
		)
		self.assertEqual(saved["discount_class"], "Order")

	def test_only_creating_a_discount_reports_it(self):
		with patch("commera.api.admin.discounts.telemetry.capture") as capture:
			saved = self.save()
			admin_discounts.save_discount({**saved, "value": 20})

		capture.assert_called_once_with("discount_created")

	def test_changing_an_unused_code_replaces_it(self):
		saved = self.save(code="zz-first")

		updated = admin_discounts.save_discount({**saved, "code": "zz-second"})

		self.assertEqual(updated["code"], "ZZ-SECOND")
		self.assertFalse(frappe.db.exists("Commera Discount Code", "ZZ-FIRST"))

	def test_a_used_code_stops_working_once_it_is_replaced(self):
		saved = self.save(code="zz-before")
		frappe.db.set_value("Commera Discount Code", "ZZ-BEFORE", "times_used", 1)

		updated = admin_discounts.save_discount({**saved, "code": "zz-after"})

		self.assertEqual(updated["code"], "ZZ-AFTER")
		self.assertIsNone(get_code_discount("ZZ-BEFORE"))
		self.assertEqual(get_code_discount("ZZ-AFTER"), saved["name"])
		self.assertEqual(get_code_owner("ZZ-BEFORE"), saved["name"])

	def test_a_replaced_code_works_again_when_it_is_put_back(self):
		saved = self.save(code="zz-before")
		frappe.db.set_value("Commera Discount Code", "ZZ-BEFORE", "times_used", 1)
		updated = admin_discounts.save_discount({**saved, "code": "zz-after"})

		restored = admin_discounts.save_discount({**updated, "code": "zz-before"})

		self.assertEqual(restored["code"], "ZZ-BEFORE")
		self.assertEqual(get_code_discount("ZZ-BEFORE"), saved["name"])
		self.assertFalse(frappe.db.exists("Commera Discount Code", "ZZ-AFTER"))

	def test_shoppers_read_the_new_code_after_a_change(self):
		saved = self.save(code="zz-typo", eligibility="First Order")

		updated = admin_discounts.save_discount({**saved, "code": "zz-fixed"})
		result = admin_discounts.test_discount(
			updated, [{"item_code": self.shirt, "qty": 1}], codes=["zz-fixed"]
		)

		self.assertEqual(updated["title"], "ZZ-FIXED")
		self.assertTrue(result["codes"][0]["reason"].startswith("ZZ-FIXED "), result["codes"])

	def test_a_title_of_its_own_stays_when_the_code_changes(self):
		saved = self.save(code="zz-one", title="Diwali offer")

		updated = admin_discounts.save_discount({**saved, "code": "zz-two"})

		self.assertEqual(updated["title"], "Diwali offer")

	def test_specific_customers_are_saved_and_read_back_with_their_names(self):
		saved = self.save(eligibility="Specific Customers", customers=[{"customer": self.customer.name}])

		self.assertEqual(
			saved["customers"],
			[{"customer": self.customer.name, "customer_name": self.customer.customer_name}],
		)

	def test_the_list_filters_by_tab_and_finds_by_code(self):
		scheduled = self.save(starts_on=add_days(today(), 5))
		active = self.save(code="zz-findme")

		scheduled_names = [row["name"] for row in admin_discounts.get_discounts("scheduled")["discounts"]]
		found = admin_discounts.get_discounts(search="ZZ-FINDME")["discounts"]

		self.assertIn(scheduled["name"], scheduled_names)
		self.assertNotIn(active["name"], scheduled_names)
		self.assertEqual([row["name"] for row in found], [active["name"]])

	def test_each_tab_lists_the_discounts_with_its_status(self):
		ended = {"starts_on": add_days(today(), -9), "ends_on": add_days(today(), -2)}
		by_status = {
			"expired": self.save(**ended)["name"],
			"disabled": self.save(enabled=0, **ended)["name"],
			"scheduled": self.save(starts_on=add_days(today(), 5))["name"],
		}

		for tab, name in by_status.items():
			listed = {row["name"] for row in admin_discounts.get_discounts(tab, page_length=100)["discounts"]}
			self.assertEqual(listed & set(by_status.values()), {name}, tab)

	def test_a_chosen_product_reads_back_with_its_name(self):
		saved = self.save(
			discount_type="Amount Off Products",
			applies_to="Specific Products",
			targets=[{"role": "Applies To", "target_type": "Item", "target": self.shirt}],
		)

		self.assertEqual(saved["targets"][0]["title"], frappe.db.get_value("Item", self.shirt, "item_name"))

	def get_history(self, name: str) -> list[str]:
		visible_types = ["milestone", {"version": []}]
		rows = get_activity_timeline("Commera Discount", name, visible_types)["activities"]
		texts = []
		for row in rows:
			data = row["data"]
			parts = [data.get(key) for key in ("label", "text", "prefix", "from", "to")]
			texts.append(" ".join(part for part in parts if part))
		return texts

	# Frappe writes no versions while testing unless it is told it is not.
	@patch.object(frappe, "in_test", False)
	def test_the_history_reads_in_the_words_of_the_form(self):
		saved = self.save(targets=[], tiers=[{"minimum_subtotal": 2000, "value": 5}], tiered=1)
		name = saved["name"]
		self.assertEqual(len(self.get_history(name)), 1)

		admin_discounts.save_discount(
			{
				**saved,
				"value": 12.5,
				"maximum_discount": 500,
				"tiers": [{"minimum_subtotal": "2000", "value": "5"}],
			}
		)
		history = self.get_history(name)
		self.assertIn("changed discount 10% 12.5%", history)
		self.assertTrue(any(row.startswith("set maximum discount to") for row in history), history)
		self.assertNotIn("changed the spend tiers", history)

		admin_discounts.save_discount(
			{"name": name, "enabled": 0, "maximum_discount": 0, "code": f"zz{frappe.generate_hash(length=6)}"}
		)
		history = self.get_history(name)
		self.assertIn("removed the maximum discount", history)
		self.assertTrue(any("deactivated this discount" in row for row in history), history)
		self.assertTrue(any(row.startswith("changed code ZZ") for row in history), history)

	@patch.object(frappe, "in_test", False)
	def get_history_after(self, *edits, **values) -> list[str]:
		saved = self.save(currency="INR", **values)
		for edit in edits:
			admin_discounts.save_discount({"name": saved["name"], **edit})
		# As a merchant reads it: a sign may be set apart by a space that does not break.
		return [row.replace("\u00a0", " ") for row in self.get_history(saved["name"])]

	def test_the_history_says_options_dates_and_money_as_the_form_does(self):
		history = self.get_history_after(
			{"ends_on": "2027-03-31", "budget": 5000.5, "maximum_discount": 750},
			{"minimum_requirement": "Subtotal", "minimum_subtotal": 999},
			{"minimum_requirement": "Quantity", "minimum_quantity": 3},
			{"minimum_requirement": "None"},
			{"eligibility": "First Order", "payment_condition": "Prepaid"},
		)

		for row in (
			"set end date to Mar 31, 2027",
			"set budget to ₹5,000.50",
			"set maximum discount to ₹750",
			"changed minimum purchase No minimum Orders from ₹999",
			"changed minimum purchase Orders from ₹999 At least 3 items",
			"changed minimum purchase At least 3 items No minimum",
			"changed who can use it Everyone First order only",
			"changed payment method Any payment method Prepaid only",
		):
			self.assertIn(row, history)

	def test_the_history_keeps_the_unit_a_value_had_at_the_time(self):
		history = self.get_history_after(
			{"value": 15},
			{"value_type": "Fixed Amount", "value": 300},
			{"value": 1400},
			{"value_type": "Percentage", "value": 20},
		)

		for row in (
			"changed discount 10% 15%",
			"changed discount 15% ₹300",
			"changed discount ₹300 ₹1,400",
			"changed discount ₹1,400 20%",
		):
			self.assertIn(row, history)
		self.assertFalse([row for row in history if "value type" in row])

	def test_a_reward_made_free_is_one_change(self):
		history = self.get_history_after(
			{"get_value_type": "Free", "get_value": 0}, get_value_type="Percentage", get_value=50
		)

		self.assertEqual(
			[row for row in history if "those items" in row],
			["changed discount on those items Percentage off Free"],
		)

	def test_a_code_with_markup_reads_as_typed_in_the_history(self):
		self.assertEqual(get_note_change(get_code_change_note("A&B", "<I>"))["to"], "<I>")

	def test_a_saved_code_is_replaced_but_not_cleared(self):
		saved = self.save(code="zz-keep")
		admin_discounts.create_codes(saved["name"], 2, "zz-gen-")

		with self.assertRaisesRegex(frappe.ValidationError, "replace ZZ-KEEP"):
			admin_discounts.save_discount({**saved, "code": ""})
		switched_off = admin_discounts.save_discount({"name": saved["name"], "enabled": 0})
		self.assertEqual(switched_off["code"], "ZZ-KEEP")

	def test_a_search_by_a_replaced_code_says_so(self):
		saved = self.save(code="zz-before")
		frappe.db.set_value("Commera Discount Code", "ZZ-BEFORE", "times_used", 1)
		admin_discounts.save_discount({**saved, "code": "zz-after"})

		[by_old] = admin_discounts.get_discounts(search="zz-before")["discounts"]
		[by_new] = admin_discounts.get_discounts(search="zz-after")["discounts"]

		self.assertEqual(by_old["matched_code"], {"code": "ZZ-BEFORE", "state": "replaced"})
		self.assertIsNone(by_new["matched_code"])

	def test_a_search_by_a_unique_code_says_whether_it_was_used(self):
		saved = self.save(code="zz-campaign")
		used, unused = generate_codes(saved["name"], 2, "zz-gen-")
		frappe.db.set_value("Commera Discount Code", used, "times_used", 1)

		for code, state in ((used, "used"), (unused, "unused")):
			[found] = admin_discounts.get_discounts(search=code.lower())["discounts"]
			self.assertEqual(found["matched_code"], {"code": code, "state": state})

	def test_half_a_use_is_refused_rather_than_saved_as_no_limit(self):
		for value in ("0.5", -1):
			with self.subTest(value=value), self.assertRaisesRegex(frappe.ValidationError, "whole number"):
				self.save(usage_limit=value)
		self.assertEqual(self.save(usage_limit="5")["usage_limit"], 5)

	def test_the_test_cart_knows_who_used_the_discount_before(self):
		saved = self.save(once_per_customer=1)
		frappe.get_doc(
			{"doctype": "Commera Discount Use", "discount": saved["name"], "customer": self.customer.name}
		).insert(ignore_permissions=True, ignore_mandatory=True, ignore_links=True)

		result = admin_discounts.test_discount(
			saved,
			[{"item_code": self.shirt, "qty": 1}],
			customer=self.customer.name,
			codes=[saved["code"]],
		)

		self.assertEqual(result["discount"], 0)
		self.assertIn("already used", result["codes"][0]["reason"])

	def test_a_unique_code_stands_in_for_the_reusable_one_in_the_test_cart(self):
		saved = self.save(code="zz-campaign")
		[unique] = generate_codes(saved["name"], 1, "zz-gen-")

		result = admin_discounts.test_discount(saved, [{"item_code": self.shirt, "qty": 1}], codes=[unique])

		[state] = result["codes"]
		self.assertEqual((state["applied"], state["is_own"], result["includes_discount"]), (True, True, True))

	def test_the_test_cart_says_when_the_discount_is_left_out(self):
		other = self.create_code(percentage=5)
		draft = {"method": "Code", "discount_type": "Amount Off Order", "value_type": "Percentage"}
		draft["value"] = 25
		lines = [{"item_code": self.shirt, "qty": 1}]

		without = admin_discounts.test_discount(draft, lines, codes=[other])
		included = admin_discounts.test_discount({**draft, "code": "zz-own"}, lines, codes=["zz-own"])

		self.assertEqual((without["includes_discount"], included["includes_discount"]), (False, True))

	def test_the_test_cart_stops_at_the_budget_checkout_has_left(self):
		saved = self.save(method="Automatic", title="zz budget", code=None, value=50, budget=100)
		lines = [{"item_code": self.shirt, "qty": 10}]

		def test_with(given: float, **edits):
			frappe.db.set_value("Commera Discount", saved["name"], "discount_given", given)
			result = admin_discounts.test_discount({**saved, **edits}, lines)
			return result["discount"], result["budget_limit"], result["budget_spent"]

		self.assertEqual(test_with(60), (40, 40, False))
		self.assertEqual(test_with(100), (100, None, True))
		self.assertEqual(test_with(60, budget=50), (50, None, True))
		self.assertEqual(test_with(100, budget=5000), (SHIRT_RATE * 5, None, False))

	def test_the_test_cart_prices_whole_quantities_only(self):
		draft = {"discount_type": "Amount Off Order", "value_type": "Percentage", "value": 10}

		for quantity in (0, 1.9, -1, ""):
			lines = [{"item_code": self.shirt, "qty": quantity}]
			with self.subTest(quantity=quantity), self.assertRaisesRegex(frappe.ValidationError, "whole"):
				admin_discounts.test_discount(draft, lines)

	def test_the_history_names_the_kind_of_targets_that_changed(self):
		groups = [{"role": "Applies To", "target_type": "Item Group", "target": "All Item Groups"}]
		history = self.get_history_after(
			{"targets": groups},
			discount_type="Amount Off Products",
			applies_to="Specific Collections",
		)

		self.assertIn("changed the collections", history)

	def test_the_history_reads_numbers_in_the_sites_number_format(self):
		with patch(
			"commera.discounts.activity.get_number_format", return_value=NumberFormat.from_string("#.###,##")
		):
			self.assertEqual(parse_number("€ 5.000,50"), 5000.5)
		self.assertEqual(parse_number("₹ 5,000.50"), 5000.5)

	def test_spend_tiers_need_different_spend_amounts(self):
		tiers = [{"minimum_subtotal": 2000, "value": 5}, {"minimum_subtotal": 2000, "value": 10}]

		with self.assertRaisesRegex(frappe.ValidationError, "different spend amount"):
			self.save(tiered=1, tiers=tiers)

	def test_spend_tiers_need_a_tier(self):
		with self.assertRaises(frappe.ValidationError):
			self.save(tiered=1, tiers=[])

	def test_the_list_carries_what_its_summary_reads(self):
		saved = self.save(
			discount_type="Amount Off Order", tiered=1, tiers=[{"minimum_subtotal": 100, "value": 5}]
		)

		row = next(
			row for row in admin_discounts.get_discounts()["discounts"] if row["name"] == saved["name"]
		)

		self.assertEqual(row["tiers"], [{"minimum_subtotal": 100, "value": 5}])
		self.assertEqual(row["combines_with_shipping"], 1)

	def test_generated_codes_download_as_csv(self):
		saved = self.save()

		admin_discounts.create_codes(saved["name"], 3, "zz-")
		admin_discounts.download_codes(saved["name"])

		self.assertEqual(admin_discounts.get_discount(saved["name"])["generated_codes"], 3)
		self.assertEqual(frappe.response["filecontent"].count("\n"), 4)

	def test_a_used_discount_cannot_be_deleted(self):
		saved = self.save()
		self.place_order(self.create_quotation({self.shirt: 1}, (saved["code"],)))

		with self.assertRaises(frappe.ValidationError):
			admin_discounts.delete_discount(saved["name"])

	def test_a_code_discount_needs_a_code(self):
		with self.assertRaisesRegex(frappe.ValidationError, "needs a code"):
			self.save(code=None)

	def test_deleting_a_discount_deletes_its_codes(self):
		saved = self.save(code="zz-gone")

		admin_discounts.delete_discount(saved["name"])

		self.assertFalse(frappe.db.exists("Commera Discount", saved["name"]))
		self.assertFalse(frappe.db.exists("Commera Discount Code", "ZZ-GONE"))

	def test_a_large_batch_of_codes_is_made_in_the_background(self):
		saved = self.save()
		jobs = []
		with patch.object(frappe, "enqueue", side_effect=lambda method, **kwargs: jobs.append(kwargs)):
			response = admin_discounts.create_codes(saved["name"], MAX_CODES_IN_REQUEST + 1, "zz-")

		self.assertEqual(response, {"created": 0, "queued": MAX_CODES_IN_REQUEST + 1})
		self.assertEqual(jobs[0]["count"], MAX_CODES_IN_REQUEST + 1)
		self.assertEqual(admin_discounts.get_discount(saved["name"])["generated_codes"], 0)

		generate_codes(**{key: jobs[0][key] for key in ("discount", "count", "prefix")})
		self.assertEqual(
			admin_discounts.get_discount(saved["name"])["generated_codes"], MAX_CODES_IN_REQUEST + 1
		)

	def test_the_list_carries_each_discounts_currency(self):
		saved = self.save(currency=self.currency)

		row = next(
			row for row in admin_discounts.get_discounts()["discounts"] if row["name"] == saved["name"]
		)

		self.assertEqual(row["currency"], self.currency)

	def test_the_test_cart_prices_an_unsaved_draft(self):
		draft = {
			"discount_type": "Amount Off Order",
			"value_type": "Percentage",
			"value": 10,
			"payment_condition": "Prepaid",
		}

		prepaid = admin_discounts.test_discount(draft, [{"item_code": self.shirt, "qty": 2}])
		cod = admin_discounts.test_discount(draft, [{"item_code": self.shirt, "qty": 2}], payment_kind="cod")

		self.assertEqual((prepaid["subtotal"], prepaid["discount"]), (2 * SHIRT_RATE, 18))
		self.assertEqual(cod["discount"], 0)
		self.assertEqual(len(cod["reasons"]), 1)

	def test_test_cart_can_price_a_rate_without_saving_a_quotation(self):
		draft = {"discount_type": "Amount Off Order", "value_type": "Percentage", "value": 10}
		lines = [{"item_code": self.shirt, "qty": 2}]
		before = frappe.db.count("Quotation")
		account = frappe.db.get_value("Account", {"root_type": "Income", "is_group": 0})
		with patch("commera.checkout.charges.get_charge_account", return_value=account):
			result = admin_discounts.test_discount(draft, lines, delivery=70)
		estimate = result["estimate"]
		self.assertEqual(estimate["delivery"], 70)
		self.assertEqual(estimate["payable"], result["total"] + 70 + estimate["tax"] + estimate["rounding"])
		self.assertEqual(frappe.db.count("Quotation"), before)

	def test_the_test_cart_reads_a_typed_zero_limit_as_no_limit(self):
		draft = {
			"discount_type": "Amount Off Order",
			"value_type": "Percentage",
			"value": "10",
			"usage_limit": "0",
		}

		result = admin_discounts.test_discount(draft, [{"item_code": self.shirt, "qty": 2}])

		self.assertEqual(result["discount"], 18)

	def test_the_test_cart_reads_a_typed_zero_buy_x_get_y_limit_as_no_limit(self):
		draft = {
			"discount_type": "Buy X Get Y",
			"buy_requirement": "Quantity",
			"buy_value": 1,
			"get_quantity": 1,
			"get_value_type": "Free",
			"uses_per_order": "0",
			"targets": [
				{"role": "Buys", "target_type": "Item", "target": self.shirt},
				{"role": "Gets", "target_type": "Item", "target": self.cap},
			],
		}
		lines = [{"item_code": item, "qty": 2} for item in (self.shirt, self.cap)]

		self.assertEqual(admin_discounts.test_discount(draft, lines)["discount"], 2 * CAP_RATE)

	def test_target_search_finds_products(self):
		matches = admin_discounts.search_targets("Item", self.shirt)

		self.assertEqual([match["value"] for match in matches], [self.shirt])

	def test_a_code_already_in_use_is_refused_in_any_case(self):
		self.save(code="zz-taken")

		with self.assertRaises(frappe.DuplicateEntryError):
			self.save(code="ZZ-Taken")

	def test_an_end_date_before_the_start_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.save(starts_on=add_days(today(), 5), ends_on=add_days(today(), 1))

	def test_a_percentage_over_100_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.save(value=150)

	def test_search_finds_a_discount_by_one_of_its_generated_codes(self):
		saved = self.save()
		admin_discounts.create_codes(saved["name"], 2, "zz-gen-")
		generated = frappe.get_all(
			"Commera Discount Code", {"discount": saved["name"], "is_generated": 1}, pluck="name", limit=1
		)[0]

		found = admin_discounts.get_discounts(search=generated.lower())["discounts"]

		self.assertEqual([row["name"] for row in found], [saved["name"]])

	def test_a_guest_cannot_create_codes(self):
		saved = self.save()
		frappe.set_user("Guest")

		with self.assertRaises(frappe.PermissionError):
			admin_discounts.create_codes(saved["name"], 5, "zz-")

	def test_the_test_cart_says_how_much_more_to_spend(self):
		draft = {
			"discount_type": "Amount Off Order",
			"value_type": "Percentage",
			"value": 10,
			"minimum_requirement": "Subtotal",
			"minimum_subtotal": 500,
		}

		result = admin_discounts.test_discount(draft, [{"item_code": self.shirt, "qty": 1}])

		self.assertEqual(result["discount"], 0)
		[reason] = result["reasons"]
		self.assertIn("410", reason)
		self.assertTrue(reason.startswith("Add "))
		self.assertTrue(reason.endswith("more to use this discount."))

	def test_the_test_cart_waits_for_a_code_discounts_code(self):
		draft = {"method": "Code", "code": "zz-draft", "discount_type": "Amount Off Order"}
		draft.update({"value_type": "Percentage", "value": 10})
		lines = [{"item_code": self.shirt, "qty": 2}]

		before = admin_discounts.test_discount(draft, lines)
		after = admin_discounts.test_discount(draft, lines, codes=["ZZ-Draft"])

		self.assertEqual((before["discount"], before["codes"]), (0, []))
		self.assertEqual(after["discount"], 18)
		self.assertEqual(
			after["codes"],
			[{"code": "ZZ-DRAFT", "applied": True, "amount": 18, "reason": None, "is_own": True}],
		)

	def test_the_test_cart_stacks_another_live_code(self):
		other = self.create_code(amount=5, item_codes=(self.shirt,), combines_with_order=1)
		draft = {"discount_type": "Amount Off Order", "value_type": "Percentage", "value": 10}
		draft.update({"method": "Code", "code": "zz-draft", "combines_with_product": 1})

		result = admin_discounts.test_discount(
			draft, [{"item_code": self.shirt, "qty": 1}], codes=["zz-draft", other]
		)

		amounts = {row["code"]: row["amount"] for row in result["codes"]}
		self.assertEqual(amounts, {"ZZ-DRAFT": (SHIRT_RATE - 5) * 0.1, other: 5})
		self.assertEqual(result["discount"], sum(amounts.values()))

	def test_the_test_cart_explains_a_code_that_does_not_combine(self):
		other = self.create_code(percentage=5)
		draft = {"discount_type": "Amount Off Order", "value_type": "Percentage", "value": 10}
		draft.update({"method": "Code", "code": "zz-draft", "combines_with_order": 0})

		result = admin_discounts.test_discount(
			draft, [{"item_code": self.shirt, "qty": 1}], codes=["zz-draft", other]
		)

		[own, refused] = result["codes"]
		self.assertTrue(own["applied"])
		self.assertFalse(refused["applied"])
		self.assertIn("doesn't combine with ZZ-DRAFT", refused["reason"])

	def test_the_test_cart_refuses_codes_checkout_would_refuse(self):
		draft = {"method": "Code", "code": "zz-draft", "discount_type": "Amount Off Order"}
		draft.update({"value_type": "Percentage", "value": 10})
		lines = [{"item_code": self.shirt, "qty": 1}]
		shipping = self.create_code(discount_type="Free Shipping", shipping_percentage=100)

		for codes, message in (
			(["zz-unknown"], "not a valid discount code"),
			(["zz-draft", "ZZ-DRAFT"], "already applied"),
			([shipping], "only discounts delivery"),
		):
			with self.subTest(codes=codes), self.assertRaisesRegex(frappe.ValidationError, message):
				admin_discounts.test_discount(draft, lines, codes=codes)
