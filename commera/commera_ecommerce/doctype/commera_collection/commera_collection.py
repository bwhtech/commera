# Copyright (c) 2025, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class CommeraCollection(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from commera.commera_ecommerce.doctype.collection_product.collection_product import CollectionProduct

		enabled: DF.Check
		meta_description: DF.SmallText | None
		meta_title: DF.Data | None
		noindex: DF.Check
		og_image: DF.AttachImage | None
		products: DF.Table[CollectionProduct]
		route_slug: DF.Data | None
		title: DF.Data
	# end: auto-generated types

	def validate(self):
		self.validate_route_slug()

	def validate_route_slug(self):
		from commera.product_collections import get_route_slug

		typed = self.route_slug
		self.route_slug = frappe.scrub(self.route_slug or self.title)
		duplicate = frappe.get_all(
			"Commera Collection",
			filters={"route_slug": self.route_slug, "name": ["!=", self.name]},
			limit=1,
			pluck="name",
		)
		if not duplicate:
			return
		if typed:
			frappe.throw(
				frappe._("Route slug '{0}' is already used by {1}").format(self.route_slug, duplicate[0])
			)
		self.route_slug = get_route_slug(self.route_slug, self.name)
