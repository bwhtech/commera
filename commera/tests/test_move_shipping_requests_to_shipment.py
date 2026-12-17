from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from commera.patches import move_shipping_requests_to_shipment as patch_module

REQUEST = "Shipping Request"
PARCEL = "Shipping Parcel"


def make_doctype(name, fields, istable=0):
	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": name,
			"module": "Shipping",
			"custom": 1,
			"istable": istable,
			"fields": [
				{"fieldname": field, "fieldtype": kind, "label": field, "options": options}
				for field, kind, options in fields
			],
			"permissions": [] if istable else [{"role": "System Manager", "read": 1}],
		}
	).insert()


class TestMoveShippingRequestsToShipment(IntegrationTestCase):
	"""Real commits: the patch commits each batch, and DDL commits anyway."""

	def setUp(self):
		parcel_fields = [(field, "Float", None) for field in patch_module.PARCEL_FIELDS]
		make_doctype(PARCEL, parcel_fields, istable=1)
		fields = [("company", "Data", None), ("status", "Data", None), ("awb", "Data", None)]
		make_doctype(REQUEST, [*fields, ("parcels", "Table", PARCEL)])
		company = frappe.db.get_value("Company", {}, "name")
		self.requests = [
			frappe.get_doc(
				{
					"doctype": REQUEST,
					"company": company,
					"status": "Delivered",
					"awb": f"AWB-{index}",
					"parcels": [{"weight": 1, "count": 1}],
				}
			)
			.insert()
			.name
			for index in range(3)
		]
		# A failed patch run rolls back to here.
		frappe.db.commit()  # nosemgrep
		self.addCleanup(self.delete_shipments)

	def delete_shipments(self):
		frappe.db.rollback()
		if shipments := self.get_shipments():
			frappe.db.delete("Shipment Parcel", {"parent": ("in", shipments)})
			frappe.db.delete("Shipment", {"name": ("in", shipments)})
		for doctype in (REQUEST, PARCEL):
			frappe.delete_doc("DocType", doctype, force=True, ignore_missing=True)
			frappe.db.sql_ddl(f"drop table if exists `tab{doctype}`")
		# The patch committed its Shipments, so their cleanup commits too.
		frappe.db.commit()  # nosemgrep

	def get_shipments(self):
		return frappe.get_all(
			"Shipment", filters={"description_of_content": ("in", self.requests)}, pluck="name"
		)

	def test_a_failed_run_keeps_its_committed_batches_and_a_rerun_moves_only_the_rest(self):
		move_request = patch_module.move_request
		calls = []

		def fail_on_the_third(request):
			calls.append(request.name)
			move_request(request)
			if len(calls) == 3:
				raise frappe.TooManyWritesError

		with (
			patch.object(patch_module, "BATCH_SIZE", 2),
			patch.object(patch_module, "move_request", fail_on_the_third),
			self.assertRaises(frappe.TooManyWritesError),
		):
			patch_module.execute()
		frappe.db.rollback()

		self.assertEqual(len(self.get_shipments()), 2)
		self.assertEqual(frappe.get_all(REQUEST, pluck="name"), self.requests[2:])

		patch_module.execute()

		moved = frappe.get_all(
			"Shipment", filters={"name": ("in", self.get_shipments())}, pluck="description_of_content"
		)
		self.assertCountEqual(moved, self.requests)
		self.assertFalse(frappe.db.table_exists(REQUEST))

	def test_cleanup_resumes_after_the_request_table_was_dropped(self):
		frappe.delete_doc("DocType", REQUEST, force=True)
		frappe.db.sql_ddl("drop table if exists `tabShipping Request`")
		self.assertTrue(frappe.db.table_exists(PARCEL))

		patch_module.execute()

		self.assertFalse(frappe.db.exists("DocType", PARCEL))
		self.assertFalse(frappe.db.table_exists(PARCEL))
