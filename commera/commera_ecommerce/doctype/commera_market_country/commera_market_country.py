# Copyright (c) 2026, hussain@buildwithhussain.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

UNIQUE_COUNTRY = "unique_market_country"


class CommeraMarketCountry(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		country: DF.Link
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
	# end: auto-generated types

	def db_insert(self, *args, **kwargs):
		return self._run_with_savepoint(super().db_insert, *args, **kwargs)

	def db_update(self):
		return self._run_with_savepoint(super().db_update)

	def _run_with_savepoint(self, action, *args, **kwargs):
		if frappe.db.db_type != "postgres" or getattr(self, "_unique_savepoint", None):
			return action(*args, **kwargs)
		# Postgres aborts the transaction on UniqueViolation; a savepoint lets the error handler query.
		savepoint = f"market_country_{frappe.generate_hash(length=8)}"
		frappe.db.savepoint(savepoint)
		self._unique_savepoint = savepoint
		try:
			result = action(*args, **kwargs)
		except Exception:
			raise
		else:
			frappe.db.release_savepoint(savepoint)
			return result
		finally:
			self._unique_savepoint = None

	def show_unique_validation_message(self, e):
		"""Another market claimed this country after validate() read the countries,
		or a row of this market still held it: validate() refuses plain duplicates."""
		from commera.commera_ecommerce.doctype.commera_market.commera_market import throw_country_taken

		if savepoint := getattr(self, "_unique_savepoint", None):
			frappe.db.rollback(save_point=savepoint)
			frappe.db.release_savepoint(savepoint)
			self._unique_savepoint = None
		market = frappe.db.get_value(
			self.doctype, {"country": self.country, "name": ["!=", self.name]}, "parent"
		)
		if market == self.parent:
			frappe.throw(
				_("{0} is already on another row of this market.").format(frappe.bold(self.country)),
				title=_("Duplicate Country"),
				exc=frappe.UniqueValidationError,
			)
		throw_country_taken(self.country, market, frappe.UniqueValidationError)


def on_doctype_update():
	frappe.db.add_unique("Commera Market Country", ["country"], constraint_name=UNIQUE_COUNTRY)
