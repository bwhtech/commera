from frappe import _, _lt
from frappe.utils.data import flt

from commera.orders.shopper_view.labels import format_day_label

PICKUP_LABELS = {
	"shipped": _lt("Ready for pickup"),
	"delivered": _lt("Picked up"),
	"partly_fulfilled": _lt("Partly ready"),
	"partly_delivered": _lt("Partly picked up"),
}


def describe_pickup_stage(stage: dict) -> dict:
	key = "shipped" if stage["key"] == "out_for_delivery" else stage["key"]
	return {"key": key, "label": str(PICKUP_LABELS[key])} if key in PICKUP_LABELS else stage


def build_pickup_headline(
	key: str, sig: dict, unfulfilled_items: list[dict], return_info: dict
) -> tuple[str, str] | None:
	if key == "delivered":
		picked_up_on = format_day_label(
			sig.get("delivered_at"), lowercase_relative=True, include_year=True, with_on_prefix=True
		)
		headline = _("Picked up {0}").format(picked_up_on) if picked_up_on else _("Your order was picked up.")
		if return_info.get("can_return") and return_info.get("return_headline"):
			return headline, return_info["return_headline"]
		return headline, _("All items in this order have been picked up")
	if key in ("partly_fulfilled", "partly_delivered"):
		unfulfilled_qty = int(sum(flt(item["qty"]) for item in unfulfilled_items))
		headline = (
			_("Part of your order is ready for pickup")
			if sig.get("shipped_count")
			else _("Part of your order was picked up")
		)
		return headline, summarise_pickup(sig, unfulfilled_qty)
	if key == "shipped":
		headline = (
			_("The rest of your order is ready for pickup")
			if sig.get("delivered_count")
			else _("Your order is ready for pickup")
		)
		return headline, get_collect_line(sig.get("pickup_store"))
	if key in ("packed", "delivery_note_drafted"):
		return _("Preparing for pickup"), _("We are packing your items. They are not ready to collect yet.")
	return None


def describe_package_pickup(status: str, picked_up_at, pickup_store: dict | None) -> str:
	if status == "delivered":
		picked_up_on = format_day_label(picked_up_at, lowercase_relative=True)
		return _("Picked up {0}").format(picked_up_on) if picked_up_on else _("Picked up")
	if status == "fulfilled":
		return get_collect_line(pickup_store) or _("Ready for pickup")
	return _("Being packed for pickup")


def get_collect_line(pickup_store: dict | None) -> str:
	return _("Collect it from {0}").format(pickup_store["title"]) if pickup_store else ""


def summarise_pickup(sig: dict, unfulfilled_qty: int) -> str:
	parts = []
	if picked_up := sig.get("delivered_count"):
		parts.append(
			_("1 package picked up") if picked_up == 1 else _("{0} packages picked up").format(picked_up)
		)
	if ready := sig.get("shipped_count"):
		parts.append(_("1 package ready") if ready == 1 else _("{0} packages ready").format(ready))
	if preparing := sig.get("preparing_count"):
		parts.append(_("1 preparing") if preparing == 1 else _("{0} preparing").format(preparing))
	if unfulfilled_qty:
		parts.append(
			_("1 unit not ready yet")
			if unfulfilled_qty == 1
			else _("{0} units not ready yet").format(unfulfilled_qty)
		)
	return " · ".join(parts)


def describe_pickup_next_step(key: str, sig: dict, unfulfilled_qty: int, amount_to_pay: str) -> str | None:
	if key == "delivered":
		picked_up_on = format_day_label(sig.get("delivered_at"), lowercase_relative=True)
		return _("Picked up {0}").format(picked_up_on) if picked_up_on else _("All items picked up")
	if key in ("partly_fulfilled", "partly_delivered"):
		return summarise_pickup(sig, unfulfilled_qty)
	if key == "shipped":
		pay_line = _("Pay {0} at pickup").format(amount_to_pay) if amount_to_pay else ""
		return " · ".join([part for part in (get_collect_line(sig.get("pickup_store")), pay_line) if part])
	if key in ("packed", "delivery_note_drafted"):
		return _("Packing your items for pickup")
	if key == "to_fulfil":
		return _("Confirmed · Not ready to collect yet")
	if key == "confirmation_pending" and amount_to_pay:
		return _("Awaiting store confirmation · Pay at pickup")
	return None
