# Copyright (c) 2026, company@bwhstudios.com and Contributors
"""Every dashboard endpoint refuses a signed-in shopper, even one who names a real record."""

import importlib
import inspect
import pkgutil
from unittest.mock import patch

import frappe

import commera.api.admin as admin_package
from commera.api.admin.catalog import create_collection
from commera.api.admin.discounts import save_discount
from commera.tests.test_admin_orders import make_test_sales_order
from commera.tests.test_order_access import make_website_user
from commera.tests.test_order_status import deliver
from commera.tests.test_product_onboarding import ProductOnboardingTestCase
from commera.tests.test_webhooks import make_webhook

# These answer a shopper with nothing from the store.
EMPTY_ANSWERS = {
	"automations.search_automation_doctypes": [],
	"builder_theme.get_theme_access": {"can_read": False, "can_create": False},
	"mobile.unregister_device_token": {"token": "x"},
	"sample_products.remove_sample_products": {"removed": [], "kept": []},
	"theme.get_store_themes": [],
}
# These read a record first, and the test site has none of that kind.
MISSING_RECORDS = {
	"automations.delete_automation",
	"automations.set_automation_enabled",
	"builder_theme.get_theme_bar",
	"catalog.get_variant_job_status",
	"catalog.retry_variant_job",
	"webhooks.get_webhook_log",
	"webhooks.replay",
}


def get_admin_endpoints() -> dict:
	endpoints = {}
	for module_info in pkgutil.iter_modules(admin_package.__path__):
		module = importlib.import_module(f"{admin_package.__name__}.{module_info.name}")
		for name, function in vars(module).items():
			if inspect.isfunction(function) and function.__module__ == module.__name__:
				if function in frappe.whitelisted:
					endpoints[f"{module_info.name}.{name}"] = function
	return endpoints


def get_blank_value(parameter: inspect.Parameter):
	annotation = str(parameter.annotation)
	for type_name, value in (("list", []), ("dict", {}), ("float", 1.0), ("int", 1), ("bool", 1)):
		if type_name in annotation:
			return value
	return "x"


class TestAdminEndpointAccess(ProductOnboardingTestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		super().setUp()
		sales_order = make_test_sales_order()
		self.names = {
			"sales_order": sales_order.name,
			"order_id": sales_order.name,
			"delivery_note": deliver(sales_order, submit=False).name,
			"customer": sales_order.customer,
			"item_template": self.item_template,
			"item_templates": [self.item_template],
			"style_attribute_variant": self.variant.name,
			"attribute": self.attribute,
			"collection": create_collection(f"Access {self.suffix}")["name"],
			"warehouse": self.warehouse,
			"webhook": make_webhook(["order_placed"]).name,
			"theme": frappe.db.get_value("Shop Theme", {}, "name"),
			"tab": "payments",
			"target_type": "Item",
		}
		self.names_by_module = {
			"discounts": self.make_discount(),
			"reviews": self.make_review(),
			"webhooks": self.names["webhook"],
		}

	def make_discount(self) -> str:
		return save_discount(
			{
				"method": "Code",
				"discount_type": "Amount Off Order",
				"value_type": "Percentage",
				"value": 10,
				"code": f"zz{self.suffix}",
			}
		)["name"]

	def make_review(self) -> str:
		review = frappe.get_doc(
			{
				"doctype": "Product Review",
				"name": frappe.generate_hash(length=10),
				"variant": self.variant.name,
				"rating": 5,
			}
		)
		review.db_insert()
		return review.name

	def get_arguments(self, endpoint: str, function) -> dict:
		names = {**self.names, "name": self.names_by_module.get(endpoint.split(".")[0], "x")}
		if endpoint == "desk_forms.get_form_settings":
			names["doctype"] = "Style Attribute Variant"
		return {
			parameter.name: names.get(parameter.name, get_blank_value(parameter))
			for parameter in inspect.signature(function).parameters.values()
			if parameter.default is parameter.empty
			and parameter.kind in (parameter.POSITIONAL_OR_KEYWORD, parameter.KEYWORD_ONLY)
		}

	def test_a_shopper_is_refused_by_every_endpoint(self):
		endpoints = get_admin_endpoints()
		self.assertGreater(len(endpoints), 300)
		frappe.set_user(make_website_user())

		for endpoint, function in endpoints.items():
			arguments = self.get_arguments(endpoint, function)
			frappe.db.savepoint("endpoint")
			with self.subTest(endpoint=endpoint), patch.object(frappe.db, "commit"):
				if endpoint in EMPTY_ANSWERS:
					self.assertEqual(function(**arguments), EMPTY_ANSWERS[endpoint])
				else:
					refusal = (
						frappe.DoesNotExistError if endpoint in MISSING_RECORDS else frappe.PermissionError
					)
					self.assertRaises(refusal, function, **arguments)
			frappe.db.rollback(save_point="endpoint")

	def test_no_endpoint_is_open_to_guests(self):
		for endpoint, function in get_admin_endpoints().items():
			with self.subTest(endpoint=endpoint):
				self.assertNotIn(function, frappe.guest_methods)
