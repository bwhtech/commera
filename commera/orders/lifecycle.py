# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import N_, _
from frappe.query_builder import Case
from frappe.query_builder.functions import Coalesce, Max, Min, Sum
from frappe.utils.data import cint, cstr, flt, get_datetime, getdate

from commera.catalog.images import get_item_images
from commera.catalog.option_rules import DEFAULT_OPTION_VALUE
from commera.orders.digital import needs_shipping, pick_digital_names, read_gift_card_states
from commera.orders.pickup import is_store_pickup

PAGE_LENGTH = 20

# Caps the IN lists the batched lifecycle reads build from a page.
MAX_PAGE_LENGTH = 100

OPEN_STATUSES = ("To Deliver and Bill", "To Deliver", "To Bill")

ORDER_FIELDS = (
	"name",
	"customer",
	"customer_name",
	"contact_email",
	"contact_phone",
	"contact_mobile",
	"transaction_date",
	"creation",
	"order_type",
	"status",
	"docstatus",
	"currency",
	"conversion_rate",
	"total",
	"net_total",
	"discount_amount",
	"total_taxes_and_charges",
	"grand_total",
	"rounded_total",
	"disable_rounded_total",
	"rounding_adjustment",
	"base_grand_total",
	"base_rounded_total",
	"shipping_rule",
	"per_delivered",
	"total_qty",
	"custom_ecommerce_payment_mode",
	"custom_ecommerce_status",
	"custom_delivery_option",
	"custom_is_store_pickup",
	"custom_store",
	"custom_discount_allocations",
	"custom_cart_attributes",
	"shipping_address",
	"shipping_address_name",
	"customer_address",
	"address_display",
	"company",
	"company_address",
	"po_no",
	"commera_b2b_quote",
	"commera_contains_gift_card",
	"commera_digital_only",
	"commera_gift_card_amount",
	"commera_gift_card_allocations",
	"modified",
)

# Priority order, read top-down: an order is described by the furthest rung it has reached.
STAGE_LABELS = {
	"cancelled": N_("Cancelled"),
	"returned": N_("Returned"),
	"partially_returned": N_("Partially returned"),
	"delivered": N_("Delivered"),
	"shipped": N_("Shipped"),
	# Everything went out but no carrier reports on it: to the owner that is still "Shipped".
	"fulfilled": N_("Shipped"),
	"partly_fulfilled": N_("Partly shipped"),
	"packed": N_("Packed"),
	"delivery_note_drafted": N_("Packing"),
	"to_fulfil": N_("To ship"),
	"gift_card_unissued": N_("To send"),
	"gift_card_scheduled": N_("Scheduled"),
	"gift_card_sending": N_("Issued"),
	"gift_card_sent": N_("Sent"),
	"gift_card_failed": N_("Not sent"),
	"gift_card_disabled": N_("Disabled"),
	# An unsubmitted order is waiting on the owner, which is what "Draft" failed to tell them.
	"confirmation_pending": N_("Confirmation pending"),
}
PICKUP_STAGE_LABELS = {
	**STAGE_LABELS,
	"delivered": N_("Picked up"),
	"shipped": N_("Ready for pickup"),
	"fulfilled": N_("Ready for pickup"),
	"partly_fulfilled": N_("Partly ready"),
	"to_fulfil": N_("To prepare"),
}

# Sequential timeline, unlike STAGE_LABELS above, which is a priority ordering.
STEP_SEQUENCE = (
	"confirmation_pending",
	"to_fulfil",
	"delivery_note_drafted",
	"packed",
	"shipped",
	"delivered",
)
STEP_POSITIONS = {key: index for index, key in enumerate(STEP_SEQUENCE)}

# Milestone wording, not badge wording; same keys as STAGE_LABELS.
# Shop owners don't know what a Delivery Note is, so the wording stays plain even where the key isn't.
STEP_LABELS = {
	"confirmation_pending": N_("To confirm"),
	"to_fulfil": N_("Confirmed"),
	"delivery_note_drafted": N_("Packing"),
	"packed": N_("Packed"),
	"shipped": N_("Shipped"),
	"delivered": N_("Delivered"),
	"cancelled": N_("Cancelled"),
	"returned": N_("Returned"),
}
PICKUP_STEP_LABELS = {
	**STEP_LABELS,
	"shipped": N_("Ready for pickup"),
	"delivered": N_("Picked up"),
}

# A passed node names what happened, not what the order was waiting for.
DONE_STEP_LABELS = {"confirmation_pending": N_("Placed")}

# Rungs that annotate the dispatch node instead of earning a node of their own.
QUANTITY_STAGES = {"partly_fulfilled": "shipped", "fulfilled": "shipped"}

# These END the path rather than sitting on it.
TERMINAL_STAGES = ("cancelled", "returned")

# Anything unlisted (Draft, Ready To Ship, Cancelled) has not physically moved.
SHIPMENT_STAGES = {
	"Delivered": "delivered",
	"RTO": "returned",
	"Pickup Scheduled": "shipped",
	"In Transit": "shipped",
	"Out For Delivery": "shipped",
	"Undelivered": "shipped",
	"Lost": "shipped",
}

# Rungs where the order no longer waits on the owner; `shipped` is here deliberately.
SETTLED_STAGES = frozenset({"cancelled", "returned", "partially_returned", "delivered", "shipped"})


def get_returned_orders():
	line = frappe.qb.DocType("Delivery Note Item")
	return (
		frappe.qb.from_(line)
		.select(line.against_sales_order)
		.where((line.docstatus == 1) & (line.qty < 0) & line.against_sales_order.notnull())
	)


def get_unshipped_orders(names=None):
	"""Count gross dispatches per order line. Replacements cannot cover a different unshipped line."""
	item = frappe.qb.DocType("Sales Order Item")
	line = frappe.qb.DocType("Delivery Note Item")
	return (
		frappe.qb.from_(item)
		.left_join(line)
		.on((line.so_detail == item.name) & (line.docstatus == 1) & (line.qty > 0))
		.select(item.parent)
		.where(
			(item.delivered_by_supplier == 0)
			& (item.commera_is_gift_card == 0)
			& item.parent.isin(names or get_returned_orders())
		)
		.groupby(item.parent, item.name, item.qty)
		.having(Coalesce(Sum(line.qty), 0) < item.qty)
	)


def get_in_transit_orders(names=None):
	"""A submitted return can coexist with another parcel still in transit."""
	line = frappe.qb.DocType("Delivery Note Item")
	note = frappe.qb.DocType("Delivery Note")
	link = frappe.qb.DocType("Shipment Delivery Note")
	shipment = frappe.qb.DocType("Shipment")
	latest = Max(shipment.creation)
	delivered = Max(
		Case().when(shipment.custom_shipment_status.isin(["Delivered", "RTO"]), shipment.creation)
	)
	return (
		frappe.qb.from_(line)
		.join(note)
		.on(note.name == line.parent)
		.left_join(link)
		.on((link.delivery_note == note.name) & (link.docstatus < 2))
		.left_join(shipment)
		.on(
			(shipment.name == link.parent)
			& (shipment.docstatus < 2)
			& (shipment.custom_shipment_status != "Cancelled")
		)
		.select(line.against_sales_order)
		.where(line.against_sales_order.isin(names or get_returned_orders()))
		.where(
			(note.docstatus == 1)
			& (note.is_return == 0)
			& (Coalesce(note.custom_fulfilment_status, "") != "Delivered")
		)
		.groupby(line.against_sales_order, note.name, note.custom_fulfilment_status)
		.having(
			((latest.isnull()) & (note.custom_fulfilment_status == "Fulfilled"))
			| (latest.notnull() & (delivered.isnull() | (latest > delivered)))
		)
	)


def get_manually_delivered_orders():
	line = frappe.qb.DocType("Delivery Note Item")
	note = frappe.qb.DocType("Delivery Note")
	return (
		frappe.qb.from_(line)
		.join(note)
		.on(note.name == line.parent)
		.select(line.against_sales_order)
		.where((note.docstatus == 1) & (note.is_return == 0))
		.groupby(line.against_sales_order)
		.having(Min(Case().when(note.custom_fulfilment_status == "Delivered", 1).else_(0)) == 1)
	)


def get_orders_by_latest_shipment(stage: str):
	"""The orders whose newest shipment puts them on `stage`, as a subquery. Only the latest counts: a
	rebooked order carries a stale older request that must not decide its stage."""
	shipment = frappe.qb.DocType("Shipment")
	statuses = tuple(status for status, status_stage in SHIPMENT_STAGES.items() if status_stage == stage)
	newest_match = Max(
		Case().when(shipment.custom_shipment_status.isin(statuses), shipment.creation).else_(None)
	)
	return (
		frappe.qb.from_(shipment)
		.select(shipment.custom_sales_order)
		.where(shipment.docstatus < 2)
		.where(shipment.custom_sales_order.notnull())
		.groupby(shipment.custom_sales_order)
		.having(newest_match == Max(shipment.creation))
	)


def describe_state(order, lifecycle=None, payment_state: dict | None = None):
	"""Where this order sits on the fulfilment ladder: a stable key plus the owner-facing label. Pass
	`payment_state` to word an unpaid order as build_order_tab files it."""
	lifecycle = lifecycle or frappe._dict()
	key = pick_stage(order, lifecycle)
	# A confirmed order still waiting for its money sits in the Unpaid tab, so it is not "To ship".
	if key in ("to_fulfil", "gift_card_unissued") and (payment_state or {}).get("key") == "pending":
		return {"key": "awaiting_payment", "label": _("Awaiting payment")}
	label = get_stage_labels(order).get(key)
	return {"key": key, "label": _(label) if label else cstr(order.status)}


def get_stage_labels(order) -> dict:
	return PICKUP_STAGE_LABELS if is_store_pickup(order) else STAGE_LABELS


def pick_stage(order, lifecycle) -> str:
	"""The furthest rung this order has reached, tried from the top of the ladder down."""
	if cint(order.docstatus) == 2:
		return "cancelled"
	if cint(order.docstatus) == 1 and not needs_shipping(order):
		return pick_gift_card_stage(order, lifecycle)
	if lifecycle.get("has_return") and lifecycle.get("returned_qty"):
		if lifecycle.get("unshipped") and order.status != "Closed":
			return "partly_fulfilled"
		if lifecycle.get("in_transit"):
			return "shipped"
		if lifecycle.get("returned_qty", 0) < flt(order.get("total_qty")):
			return "partially_returned"
		return "returned"
	stage_from_shipment = lifecycle.get("stage_from_shipment")
	if stage_from_shipment == "returned" or (stage_from_shipment and not is_part_shipped(order)):
		return stage_from_shipment
	if lifecycle.get("has_return"):
		return "returned"
	if order.status == "Completed" or flt(order.per_delivered) >= 100:
		if lifecycle.get("all_packages_delivered"):
			return "delivered"
		return "fulfilled"
	if cint(order.get("commera_contains_gift_card")):
		if order.get("custom_ecommerce_status") == "Delivered":
			return "delivered"
		if order.get("custom_ecommerce_status") == "Shipped":
			return "shipped"
	if flt(order.per_delivered) > 0:
		return "partly_fulfilled"
	# Below fulfilment: ERPNext refuses a Packing Slip against anything but a draft Delivery Note.
	if lifecycle.get("has_packing_slip"):
		return "packed"
	if lifecycle.get("has_draft_delivery_note"):
		return "delivery_note_drafted"
	if cint(order.docstatus) == 0:
		return "confirmation_pending"
	if order.status in OPEN_STATUSES:
		return "to_fulfil"
	# On Hold, Closed and friends keep ERPNext's own word rather than a rung they never reached.
	return cstr(order.status)


def pick_gift_card_stage(order, lifecycle) -> str:
	if order.get("custom_ecommerce_status") == "Fulfilled":
		return lifecycle.get("gift_card_stage") or "gift_card_sending"
	return "gift_card_unissued" if order.status in OPEN_STATUSES else cstr(order.status)


def is_part_shipped(order) -> bool:
	# A parcel carries only the units on its Delivery Note; closing the order is what settles the rest.
	return 0 < flt(order.per_delivered) < 100 and order.status != "Closed"


def describe_progress(order, lifecycle=None) -> list:
	"""The order's walk along the fulfilment path, as the nodes a stepper draws."""
	lifecycle = lifecycle or frappe._dict()
	stage = pick_stage(order, lifecycle)
	if stage not in TERMINAL_STAGES and not needs_shipping(order):
		return []
	timestamps = read_step_timestamps(order, lifecycle)
	reached = furthest_step_reached(order, lifecycle)

	sequence = get_step_sequence(lifecycle)
	step_labels = PICKUP_STEP_LABELS if is_store_pickup(order) else STEP_LABELS

	if stage in TERMINAL_STAGES:
		steps = [
			build_step(key, "done", timestamps, step_labels)
			for key in sequence
			if STEP_POSITIONS[key] <= reached
		]
		steps.append(build_step(stage, "current", timestamps, step_labels))
		return steps

	# A stage with no node of its own borrows the dispatch node, or falls back to the paperwork.
	current = STEP_POSITIONS.get(QUANTITY_STAGES.get(stage, stage), reached)
	has_own_words = stage not in STEP_POSITIONS and stage != "fulfilled"
	note = (get_stage_labels(order).get(stage) or cstr(order.status)) if has_own_words else None

	return [
		build_step(
			key,
			get_step_state(STEP_POSITIONS[key], current),
			timestamps,
			step_labels,
			note=note if STEP_POSITIONS[key] == current else None,
		)
		for key in sequence
	]


def get_step_sequence(lifecycle) -> tuple:
	"""Packing is optional paperwork: without a Packing Slip nothing proves it happened, so the ladder
	does not draw a Packed node that would read as done with no date."""
	if lifecycle.get("has_packing_slip"):
		return STEP_SEQUENCE
	return tuple(key for key in STEP_SEQUENCE if key != "packed")


def get_step_state(position: int, current: int) -> str:
	if position < current:
		return "done"
	return "current" if position == current else "upcoming"


def build_step(key: str, state: str, timestamps: dict, step_labels: dict, note: str | None = None) -> dict:
	"""One node. `at` is only ever a date a document actually carries, never an inferred one."""
	label = DONE_STEP_LABELS.get(key, step_labels[key]) if state == "done" else step_labels[key]
	return {
		"key": key,
		"label": _(label),
		"state": state,
		"at": timestamps.get(key),
		"note": _(note) if note else None,
	}


def furthest_step_reached(order, lifecycle) -> int:
	"""How far along the sequence the paperwork proves this order got."""
	# A submitted order has cleared confirmation, so its walk starts a rung above a draft's.
	reached = 0 if cint(order.docstatus) == 0 else STEP_POSITIONS["to_fulfil"]
	if lifecycle.get("has_draft_delivery_note") or lifecycle.get("delivery_notes"):
		reached = STEP_POSITIONS["delivery_note_drafted"]
	if lifecycle.get("has_packing_slip"):
		reached = max(reached, STEP_POSITIONS["packed"])
	# A return proves the goods went out before they came back, and it is what reset per_delivered.
	if flt(order.per_delivered) > 0 or lifecycle.get("has_return") or lifecycle.get("dispatched_on"):
		reached = max(reached, STEP_POSITIONS["shipped"])
	if lifecycle.get("stage_from_shipment") in ("shipped", "delivered", "returned"):
		reached = max(reached, STEP_POSITIONS["shipped"])
	# RTO is a parcel that came back without ever arriving, so only an actual delivery scan counts.
	if lifecycle.get("stage_from_shipment") == "delivered" or lifecycle.get("all_packages_delivered"):
		reached = max(reached, STEP_POSITIONS["delivered"])
	return reached


def read_step_timestamps(order, lifecycle) -> dict:
	"""When each node happened, from the documents the lifecycle reader already fetched."""
	return {
		"confirmation_pending": order.get("creation"),
		# A draft carries an order date already, but nothing has been confirmed on it yet.
		"to_fulfil": get_event_time(order.transaction_date, order.get("creation"))
		if cint(order.docstatus)
		else None,
		"delivery_note_drafted": lifecycle.get("drafted_on"),
		"packed": lifecycle.get("packed_on"),
		"shipped": lifecycle.get("shipped_on") or lifecycle.get("dispatched_on"),
		"delivered": lifecycle.get("delivered_on"),
		# An RTO has no return document, so the carrier's word is the fallback, not the first choice.
		"returned": lifecycle.get("returned_on") or lifecycle.get("carrier_returned_on"),
		# Cancelling is the last thing that can be done to a Sales Order.
		# ponytail: modified stands in for a cancellation timestamp, revisit if a version log is read here
		"cancelled": order.get("modified") if cint(order.docstatus) == 2 else None,
	}


def get_event_time(at, created):
	"""A document's own date, never before the moment it was recorded that same day: otherwise a
	shipment posted at 10:00:00 sorts before the 10:00:01 draft it was made from."""
	if not at or not created:
		return at
	at, created = get_datetime(at), get_datetime(created)
	return max(at, created) if getdate(at) == getdate(created) else at


def keep_earliest(lifecycle, field: str, value) -> None:
	"""First of its kind wins: an order split across two delivery notes was drafted when the first
	one was, not when the last one was."""
	if not value:
		return
	current = lifecycle.get(field)
	if current is None or value < current:
		lifecycle[field] = value


def keep_latest(lifecycle, field: str, value) -> None:
	"""Last of its kind wins: an order returned in two parts came back when the last part did."""
	if not value:
		return
	current = lifecycle.get(field)
	if current is None or value > current:
		lifecycle[field] = value


def new_lifecycle():
	"""An order's blank lifecycle, so every reader can append to the lists without a guard."""
	return frappe._dict(delivery_notes=[], printable_delivery_notes=[])


def read_order_lifecycles(order_names: list, digital_names: list | None = None) -> dict:
	"""Fulfilment paperwork behind a page of orders, keyed by `cstr(name)` - an autoincrement name is an int.
	`delivery_notes` is submitted notes; `printable_delivery_notes` adds drafts but never returns."""
	if not order_names:
		return {}

	# Postgres rejects varchar = integer when an autoincrement order name arrives as an int.
	order_names = [cstr(name) for name in order_names]
	lifecycles = {name: new_lifecycle() for name in order_names}

	delivery_note_links = frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": ["in", order_names], "docstatus": ["<", 2]},
		fields=["parent", "against_sales_order", "qty", "docstatus"],
	)
	orders_by_delivery_note = {}
	for row in delivery_note_links:
		if row.docstatus == 1 and row.qty < 0:
			lifecycle = lifecycles[cstr(row.against_sales_order)]
			lifecycle.returned_qty = flt(lifecycle.returned_qty) - flt(row.qty)
		orders_by_delivery_note.setdefault(cstr(row.parent), set()).add(cstr(row.against_sales_order))

	delivery_note_names = list(orders_by_delivery_note)
	if delivery_note_names:
		package_statuses_by_order: dict[str, list[str]] = {}
		for note in frappe.get_all(
			"Delivery Note",
			filters={"name": ["in", delivery_note_names]},
			fields=[
				"name",
				"docstatus",
				"is_return",
				"creation",
				"posting_date",
				"posting_time",
				"custom_fulfilment_status",
				"custom_delivered_at",
			],
		):
			# With its time, so the activity can tell a shipment from the preparing done that morning.
			posted_at = get_event_time(
				f"{note.posting_date} {note.posting_time or '00:00:00'}", note.creation
			)
			for order_name in orders_by_delivery_note.get(cstr(note.name), ()):
				lifecycle = lifecycles.setdefault(order_name, new_lifecycle())
				if cint(note.is_return) and not cint(note.docstatus):
					continue
				if not cint(note.is_return):
					lifecycle.printable_delivery_notes.append(cstr(note.name))
				if cint(note.docstatus) == 1:
					lifecycle.delivery_notes.append(cstr(note.name))
					if cint(note.is_return):
						lifecycle.has_return = True
						keep_latest(lifecycle, "returned_on", posted_at)
						continue
					keep_earliest(lifecycle, "dispatched_on", posted_at)
					package_statuses_by_order.setdefault(order_name, []).append(
						cstr(note.custom_fulfilment_status)
					)
					if cstr(note.custom_fulfilment_status) == "Delivered" and note.custom_delivered_at:
						keep_latest(lifecycle, "delivered_on", note.custom_delivered_at)
				else:
					lifecycle.has_draft_delivery_note = True
				# A return note never dates the drafting of the outbound one.
				keep_earliest(lifecycle, "drafted_on", note.creation)

		for order_name, statuses in package_statuses_by_order.items():
			if statuses and all(status == "Delivered" for status in statuses):
				lifecycles[order_name].all_packages_delivered = True

		for slip in frappe.get_all(
			"Packing Slip",
			filters={"delivery_note": ["in", delivery_note_names], "docstatus": ["<", 2]},
			fields=["delivery_note", "creation"],
		):
			for order_name in orders_by_delivery_note.get(cstr(slip.delivery_note), ()):
				lifecycles[order_name].has_packing_slip = True
				keep_earliest(lifecycles[order_name], "packed_on", slip.creation)

	returned = [name for name, state in lifecycles.items() if state.has_return]
	if returned:
		for name in get_unshipped_orders(returned).run(pluck=True):
			lifecycles[cstr(name)].unshipped = True
		for name in get_in_transit_orders(returned).run(pluck=True):
			lifecycles[cstr(name)].in_transit = True

	read_shipment_stages(order_names, lifecycles)
	for name, gift_cards in read_gift_card_states(digital_names or []).items():
		lifecycles[name].gift_card_stage = gift_cards["key"]

	for lifecycle in lifecycles.values():
		lifecycle.delivery_notes = sorted(set(lifecycle.delivery_notes))
		lifecycle.printable_delivery_notes = sorted(set(lifecycle.printable_delivery_notes))
	return lifecycles


def read_shipment_stages(order_names: list, lifecycles: dict) -> None:
	"""Fold each order's latest carrier status into its lifecycle, in one read."""
	for shipment in frappe.get_all(
		"Shipment",
		filters={"custom_sales_order": ["in", order_names], "docstatus": ["<", 2]},
		fields=["custom_sales_order", "custom_shipment_status", "creation", "modified", "pickup_date"],
		order_by="creation desc",
	):
		lifecycle = lifecycles.get(cstr(shipment.custom_sales_order))
		if lifecycle is None or "stage_from_shipment" in lifecycle:
			continue
		stage = SHIPMENT_STAGES.get(cstr(shipment.custom_shipment_status))
		lifecycle.stage_from_shipment = stage
		if stage in ("shipped", "delivered", "returned"):
			# The carrier's pickup date wins over the booking date where the provider gave one.
			keep_earliest(lifecycle, "shipped_on", shipment.pickup_date or shipment.creation)
		if stage in ("delivered", "returned"):
			field = "delivered_on" if stage == "delivered" else "carrier_returned_on"
			keep_latest(lifecycle, field, shipment.modified)


def read_order(sales_order: str | int) -> frappe._dict:
	order = read_orders([sales_order]).get(cstr(sales_order))
	if not order:
		frappe.throw(_("Order {0} not found").format(sales_order), frappe.DoesNotExistError)
	return order


def read_orders(order_names: list, extra_fields: list | tuple = (), *, include_tags: bool = True) -> dict:
	"""Orders keyed by `cstr(name)` with their `lines`, `lifecycle` and `tags`, in the same number of
	queries however many there are. No permission check: every caller makes its own."""
	if not order_names:
		return {}

	orders = {
		cstr(order.name): order
		for order in frappe.get_all(
			"Sales Order", filters={"name": ["in", order_names]}, fields=[*ORDER_FIELDS, *extra_fields]
		)
	}
	if not orders:
		return {}

	found_names = list(orders)
	lines_by_order = read_order_lines(found_names)
	lifecycles = read_order_lifecycles(found_names, pick_digital_names(orders.values()))
	tags_by_order = {}
	if include_tags:
		for row in frappe.get_all(
			"Tag Link",
			filters={"document_type": "Sales Order", "document_name": ["in", found_names]},
			fields=["document_name", "tag"],
		):
			tags_by_order.setdefault(cstr(row.document_name), []).append(row.tag)

	for name, order in orders.items():
		order.lines = lines_by_order.get(name, [])
		order.lifecycle = lifecycles.get(name, frappe._dict())
		order.tags = tags_by_order.get(name, [])
	return orders


def read_order_lines(order_names: list[str]) -> dict[str, list]:
	lines = frappe.get_all(
		"Sales Order Item",
		filters={"parent": ["in", order_names], "parenttype": "Sales Order"},
		fields=[
			"name",
			"parent",
			"idx",
			"item_code",
			"item_name",
			"qty",
			"delivered_qty",
			"delivered_by_supplier",
			"commera_is_gift_card",
			"rate",
			"amount",
			"image",
			"custom_code_discount",
			"custom_line_attributes",
		],
		order_by="idx asc",
	)

	# The size lives on the variant's child row, not on the order line.
	sizes_by_item_code = {}
	variant_by_item_code = {}
	option_by_item_code = {}
	product_title_by_item_code = {}
	item_codes = list({row.item_code for row in lines if row.item_code})
	if item_codes:
		color_size_item = frappe.qb.DocType("Color Size Item")
		variant = frappe.qb.DocType("Style Attribute Variant")
		configurator = frappe.qb.DocType("Style Attribute Configurator")
		template = frappe.qb.DocType("Item").as_("template")
		for row in (
			frappe.qb.from_(color_size_item)
			.join(variant)
			.on(variant.name == color_size_item.parent)
			.left_join(configurator)
			.on(configurator.name == variant.configurator)
			.left_join(template)
			.on(template.name == configurator.item_template)
			.select(
				color_size_item.item_code,
				color_size_item.size,
				color_size_item.parent,
				variant.attribute_value,
				template.item_name.as_("product_title"),
			)
			.where(color_size_item.item_code.isin(item_codes))
			.where(color_size_item.parenttype == "Style Attribute Variant")
		).run(as_dict=True):
			sizes_by_item_code.setdefault(cstr(row.item_code), row.size)
			variant_by_item_code.setdefault(cstr(row.item_code), row.parent)
			product_title_by_item_code.setdefault(cstr(row.item_code), row.product_title)
			if row.attribute_value != DEFAULT_OPTION_VALUE:
				option_by_item_code.setdefault(cstr(row.item_code), row.attribute_value)

	missing_image_codes = list({row.item_code for row in lines if row.item_code and not row.image})
	image_by_item_code = get_item_images(missing_image_codes) if missing_image_codes else {}

	lines_by_order = {}
	for row in lines:
		row.size = sizes_by_item_code.get(cstr(row.item_code))
		row.option = option_by_item_code.get(cstr(row.item_code))
		row.product_title = product_title_by_item_code.get(cstr(row.item_code))
		row._variant_parent = variant_by_item_code.get(cstr(row.item_code))
		row.image = row.image or image_by_item_code.get(row.item_code)
		lines_by_order.setdefault(cstr(row.parent), []).append(row)
	return lines_by_order
