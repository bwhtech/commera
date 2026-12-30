import frappe
from frappe import _
from frappe.utils.data import cstr

from commera.abandoned_checkout.tracker import record_checkout_activity
from commera.checkout.charges import (
	add_cod_charge,
	clear_delivery_option,
	clear_pickup_charges,
	get_cod_charge,
	get_priced_checkout_summary,
	is_delivery_unavailable,
	reprice_selected_option,
	set_charges,
)
from commera.checkout.cod import get_charge_account_head
from commera.checkout.guest import (
	get_guest_cart_name,
	set_guest_cart_cookie,
	validate_guest_checkout_enabled,
)
from commera.checkout.item_price_guard import skip_auto_item_price
from commera.checkout.plugin_hooks import apply_plugin_fees
from commera.checkout.prices import get_document_market
from commera.checkout.quotation import new_cart_quotation
from commera.checkout.state import (
	fix_payment_schedule_dates,
	get_checkout_cart,
	get_quotation_for_cart,
	save_cart_quotation,
	validate_cart_is_not_in_checkout,
)
from commera.checkout.taxes import apply_market_taxes, clear_address_taxes
from commera.customers.addresses import (
	ADDRESS_TYPES,
	get_checkout_address_title,
	get_untranslated_address_name,
	is_shoppers_address,
)
from commera.customers.party import create_party, get_customer_contact, get_user_by_email
from commera.customers.sign_in import get_placeholder_first_name, validate_single_email, validate_user_names
from commera.discounts.pricing import refresh_code_discounts
from commera.localization.address_countries import AddressCountries
from commera.localization.address_states import normalize_phone, normalize_state
from commera.localization.digits import to_ascii_digits
from commera.platform.session import system_user_session
from commera.plugins.fields import get_plugin_fieldnames
from commera.plugins.hooks import get_handlers
from commera.shipping.pickup import get_pickup_addresses, get_pickup_warehouses
from commera.taxes.business import set_billing_identity
from commera.taxes.regional import india

ADDRESS_KINDS = ("billing_address", "shipping_address")


def save_guest_cart(
	cart: dict,
	email: str | None,
	*,
	defer_save: bool = False,
	billing_address: dict | None = None,
	existing_quotation=None,
):
	"""Book the browser cart to the customer of the email typed at checkout, creating the cart on first use."""
	validate_guest_checkout_enabled()
	email = cstr(email).strip().lower()
	validate_single_email(email)
	cart = get_checkout_cart(cart)
	cart_key = set_guest_cart_cookie()
	customer_name, contact_name = get_guest_party(email, billing_address=billing_address)

	if existing_quotation is not None:
		quotation = existing_quotation
		set_guest_cart_party(quotation, customer_name, contact_name, email)
	elif cart_name := get_guest_cart_name(cart_key):
		quotation = frappe.get_doc("Quotation", cart_name)
		validate_cart_is_not_in_checkout(cart_name)
		set_guest_cart_party(quotation, customer_name, contact_name, email)
	else:
		quotation = new_cart_quotation(frappe.get_cached_doc("Customer", customer_name), email, contact_name)
		quotation.custom_guest_cart_key = cart_key
	return get_quotation_for_cart(cart, quotation, defer_save=defer_save)


def set_guest_cart_party(quotation, customer_name: str, contact_name: str, email: str):
	if quotation.contact_email == email:
		return
	# Moved rather than replaced: a dropped cart with this email would surface as that account's own cart.
	quotation.update(
		{
			"party_name": customer_name,
			"customer_name": frappe.db.get_value("Customer", customer_name, "customer_name"),
			"contact_person": contact_name,
			"contact_email": email,
			"contact_display": None,
			"contact_mobile": None,
			"customer_address": None,
			"address_display": None,
			"shipping_address_name": None,
			"shipping_address": None,
		}
	)


def get_guest_party(email: str, *, billing_address: dict | None = None) -> tuple[str, str]:
	"""The customer and contact a guest's email already belongs to, else new ones with no User behind them."""
	if customer_contact := get_customer_contact(email):
		return customer_contact

	first_name = cstr((billing_address or {}).get("first_name")).strip()
	last_name = cstr((billing_address or {}).get("last_name")).strip()
	if first_name:
		validate_user_names(first_name, last_name)
		customer_name = " ".join(name for name in (first_name, last_name) if name)
	else:
		first_name = get_placeholder_first_name(email)
		last_name = ""
		customer_name = first_name

	with system_user_session():
		customer, contact = create_party(
			email, customer_name, first_name=first_name, last_name=last_name or None
		)
	return customer.name, contact.name


def set_cod_charges(quotation):
	if cod_charge := get_cod_charge(quotation):
		add_cod_charge(quotation, cod_charge, get_charge_account_head())
	# Saved even without a fee: submit keeps the cart's discounts, so this save prices them for cash on delivery.
	quotation.flags.ignore_permissions = True
	quotation.save()


def save_quotation_address(quotation, address: dict, *, guarded: bool = False, include_response: bool = True):
	for part in (address.get("billing_address"), address.get("shipping_address")):
		if part and part.get("phone_number"):
			part["phone_number"] = normalize_phone(part["phone_number"])
		if part and not part.get("is_saved") and part.get("state"):
			part["state"] = normalize_state(part.get("country"), part["state"])
	if not guarded and not quotation.is_new():
		validate_cart_is_not_in_checkout(quotation.name)
	fix_payment_schedule_dates(quotation)
	if address.get("is_store_pickup", False):
		validate_store_pickup(address.get("store_pickup_warehouse"))
		quotation.custom_store = address.get("store_pickup_warehouse")
		quotation.custom_is_store_pickup = True
		# A delivery option picked before store pickup would otherwise still be charged at payment time.
		clear_delivery_option(quotation, recalculate=False)
		set_billing_identity(quotation, address.get("billing_identity"))
		if india.is_gst_registered(quotation.company):
			# GST for a pickup follows the store, so taxes for an earlier delivery address go.
			clear_address_taxes(quotation)
			set_gst_details(quotation, pickup_warehouse=quotation.custom_store)
		apply_market_taxes(quotation, get_document_market(quotation), switched=False)
		if needs_totals_refresh(quotation):
			fill_missing_totals(quotation)
		# A delivery cart keeps its shipping rule row, and its plugin fees were priced with shipping.
		clear_pickup_charges(quotation)
		apply_plugin_fees(quotation)
		save_cart_quotation(quotation)
		quotation.flags.commera_charges_fresh = True
		record_checkout_activity(email=quotation.contact_email, quotation=quotation)

		return get_address_saved_response(quotation) if include_response else None
	quotation.custom_is_store_pickup = False
	quotation.custom_store = ""
	validate_guest_address_is_new(quotation, address)
	validate_saved_addresses_belong_to_party(quotation, address)
	validate_address_countries(quotation, address)

	if address.get("billing_address", {}).get("is_saved"):
		billing_address_name = address.get("billing_address", {}).get("address_id")
	else:
		billing_address_doc = add_billing_address(quotation.party_name, address)
		billing_address_name = billing_address_doc.name

	quotation.customer_address = billing_address_name

	if address.get("shipping_same_as_billing"):
		shipping_address_name = billing_address_name
	elif address.get("shipping_address", {}).get("is_saved"):
		shipping_address_name = address.get("shipping_address", {}).get("address_id")
	else:
		shipping_address_doc = add_shipping_address(quotation.party_name, address)
		shipping_address_name = shipping_address_doc.name

	quotation.shipping_address_name = shipping_address_name
	set_billing_identity(quotation, address.get("billing_identity"))
	clear_delivery_option(quotation, recalculate=False)
	clear_address_taxes(quotation)
	set_gst_details(quotation)
	apply_market_taxes(quotation, get_document_market(quotation), switched=False)

	has_fee_hooks = bool(get_handlers("commera_hooks", "cart_fees"))
	needs_pre_calc = bool(
		needs_totals_refresh(quotation)
		or has_fee_hooks
		or frappe.get_cached_value("Commera Settings", "Commera Settings", "shipping_rule")
	)
	if needs_pre_calc:
		fill_missing_totals(quotation)
	set_charges(quotation, recalculate=has_fee_hooks)
	save_contact_details(quotation, address)
	save_cart_quotation(quotation)
	quotation.flags.commera_charges_fresh = True
	record_checkout_activity(email=quotation.contact_email, quotation=quotation)

	return get_address_saved_response(quotation) if include_response else None


def needs_totals_refresh(quotation) -> bool:
	return bool(quotation.is_new() or not quotation.company_currency or not quotation.conversion_rate)


def fill_missing_totals(quotation):
	with system_user_session(), skip_auto_item_price():
		quotation.flags.ignore_permissions = True
		quotation.run_method("set_missing_values")
		quotation.calculate_taxes_and_totals()


def save_contact_details(quotation, address: dict):
	# Only the account holder edits their own contact; a guest who typed their email must not.
	if quotation.custom_guest_cart_key and get_user_by_email(quotation.contact_email):
		return

	# Locked: Frappe's User.on_update enqueues create_contact, which re-saves this Contact. Right after sign-up,
	# that job saving between this load and the save below would fail the shopper's address step.
	contact = frappe.get_doc("Contact", quotation.contact_person, for_update=True)
	orig_first, orig_last = contact.first_name, contact.last_name
	replace_placeholder_names(quotation, contact, address.get("billing_address", {}))
	dirty = (contact.first_name != orig_first) or (contact.last_name != orig_last)
	existing_phones = {entry.phone for entry in contact.phone_nos}

	billing_phone = address.get("billing_address", {}).get("phone_number")
	if billing_phone and billing_phone not in existing_phones:
		contact.append("phone_nos", {"phone": billing_phone})
		existing_phones.add(billing_phone)
		dirty = True

	shipping_phone = address.get("shipping_address", {}).get("phone_number")
	if shipping_phone and shipping_phone not in existing_phones:
		contact.append("phone_nos", {"phone": shipping_phone})
		dirty = True

	if dirty:
		contact.save(ignore_permissions=True)


def validate_guest_address_is_new(quotation, address: dict):
	# Saved addresses belong to the customer the email is booked to, never to the guest typing it.
	if not quotation.custom_guest_cart_key:
		return
	if address.get("billing_address", {}).get("is_saved") or address.get("shipping_address", {}).get(
		"is_saved"
	):
		raise frappe.PermissionError


def validate_checkout_addresses(quotation):
	"""A delivery needs the party's own billing and shipping addresses, both still enabled."""
	from commera.gift_cards.checkout import is_digital_only_doc

	if quotation.custom_is_store_pickup or is_digital_only_doc(quotation):
		return
	for address in {quotation.customer_address, quotation.shipping_address_name}:
		if not is_party_address(quotation.party_name, address) or not frappe.db.exists(
			"Address", {"name": address, "disabled": 0}
		):
			frappe.throw(_("Enter your address first."))


def validate_persisted_address_countries(quotation):
	from commera.gift_cards.checkout import is_digital_only_doc

	countries = AddressCountries.of(get_document_market(quotation))
	fields = ["customer_address"]
	if not quotation.custom_is_store_pickup and not is_digital_only_doc(quotation):
		fields.append("shipping_address_name")
	for field in fields:
		if address := quotation.get(field):
			countries.validate(frappe.db.get_value("Address", address, "country"))


def validate_address_countries(quotation, address: dict):
	"""Both addresses must be in the cart's market: the shopper switches markets to use another."""
	countries = AddressCountries.of(get_document_market(quotation))
	kinds = ["billing_address"] if address.get("shipping_same_as_billing") else ADDRESS_KINDS
	for kind in kinds:
		values = address.get(kind) or {}
		if not values.get("is_saved"):
			countries.validate(values.get("country"))
		elif country := get_party_address_country(quotation.party_name, values.get("address_id")):
			countries.validate(country)


def validate_saved_addresses_belong_to_party(quotation, address: dict):
	kinds = ["billing_address"] if address.get("shipping_same_as_billing") else ADDRESS_KINDS
	for kind in kinds:
		values = address.get(kind) or {}
		if values.get("is_saved") and not is_party_address(quotation.party_name, values.get("address_id")):
			raise frappe.PermissionError


def is_party_address(party_name: str | None, address_name: str | None) -> bool:
	if not party_name or not address_name:
		return False
	return bool(
		frappe.db.exists(
			"Dynamic Link",
			{
				"parenttype": "Address",
				"parent": address_name,
				"link_doctype": "Customer",
				"link_name": party_name,
			},
		)
	)


def get_party_address_country(party_name: str, address_name: str | None) -> str | None:
	# Only the party's own address: the refusal names its country.
	if is_party_address(party_name, address_name):
		return frappe.db.get_value("Address", address_name, "country")
	return None


def replace_placeholder_names(quotation, contact, billing_address: dict):
	"""Checkout names a new shopper after their email; the billing name is the first real one."""
	shopper_email = quotation.contact_email
	placeholder_name = get_placeholder_first_name(shopper_email)
	first_name = cstr(billing_address.get("first_name")).strip()
	if not first_name or contact.last_name or contact.first_name != placeholder_name:
		return

	last_name = cstr(billing_address.get("last_name")).strip()
	validate_user_names(first_name, last_name)
	full_name = " ".join(name for name in (first_name, last_name) if name)
	contact.first_name = first_name
	contact.last_name = last_name
	quotation.customer_name = full_name

	with system_user_session():
		if shopper := get_user_by_email(shopper_email):
			user = frappe.get_doc("User", shopper)
			if user.first_name == placeholder_name and not user.last_name:
				user.first_name = first_name
				user.last_name = last_name
				user.save(ignore_permissions=True)

		customer = frappe.get_doc("Customer", quotation.party_name)
		if customer.customer_name == placeholder_name:
			customer.customer_name = full_name
			customer.save(ignore_permissions=True)


def get_address_saved_response(quotation) -> dict:
	from commera.checkout.payments import get_checkout_payment_methods

	summary = get_priced_checkout_summary(quotation)
	return {
		"message": _("Addresses updated successfully"),
		"payment_methods": [] if summary["amount_due"] == 0 else get_checkout_payment_methods(quotation),
		"checkout_summary": summary,
	}


def set_gst_details(quotation, pickup_warehouse: str | None = None):
	if not india.is_installed():
		return

	india.apply_gst_details(quotation, pickup_warehouse=pickup_warehouse)


def add_billing_address(party_name, address):
	return add_party_address(party_name, address.get("billing_address", {}), "Billing")


def add_shipping_address(party_name, address):
	return add_party_address(party_name, address.get("shipping_address", {}), "Shipping")


def add_party_address(party_name, address: dict, address_type: str):
	values = {
		"address_type": address_type,
		"city": address.get("city"),
		"country": address.get("country"),
		"state": address.get("state"),
		"address_line1": address.get("full_address"),
		"address_line2": address.get("landmark"),
		"pincode": address.get("po_box"),
		"phone": address.get("phone_number"),
		"email_id": address.get("email"),
	}
	values.update(get_plugin_address_values(address))
	return add_customer_address(party_name, values)


def add_customer_address(party_name, values: dict):
	"""`values` are Address fieldnames. Callers own the party: the insert skips Address permissions."""
	if not party_name:
		frappe.throw(_("Cannot save an address without a customer"))
	address_type = values.get("address_type")
	if address_type not in ADDRESS_TYPES:
		frappe.throw(_("Address type must be one of {0}.").format(", ".join(ADDRESS_TYPES)))

	if values.get("phone"):
		values = {**values, "phone": to_ascii_digits(values["phone"])}
	# A Continue retried after a dropped response must not file the same address twice.
	if existing_address := get_party_address(party_name, values):
		return frappe.get_doc("Address", existing_address)

	address_title = get_checkout_address_title(address_type, party_name)
	address_doc = frappe.get_doc({"doctype": "Address", "address_title": address_title, **values})
	# ERPNext resolves a transaction address through Dynamic Link; unlinked addresses are refused.
	address_doc.append("links", {"link_doctype": "Customer", "link_name": party_name})
	address_doc.insert(
		ignore_permissions=True,
		set_name=get_untranslated_address_name(address_doc),
	)
	return address_doc


def get_plugin_address_values(address: dict) -> dict:
	# An unsent field must stay out: as None it would blank the field and join the dedupe filter.
	return {
		fieldname: address.get(fieldname) or None
		for fieldname in get_plugin_fieldnames("Address")
		if fieldname in address
	}


def get_party_address(party_name: str, values: dict) -> str | None:
	filters = [
		["Address", field, "=", value] if value else ["Address", field, "is", "not set"]
		for field, value in values.items()
	]
	filters += [
		["Address", "disabled", "=", 0],
		["Dynamic Link", "link_doctype", "=", "Customer"],
		["Dynamic Link", "link_name", "=", party_name],
	]
	matches = frappe.get_all("Address", filters=filters, pluck="name", order_by="creation desc", limit=1)
	return matches[0] if matches else None


def delete_shopper_address(address_id: str):
	"""Delete an address owned by the signed-in shopper."""
	if not address_id:
		frappe.throw(_("Address ID is required."))

	if not is_shoppers_address(address_id):
		frappe.throw(_("Cannot delete address"))

	address_doc = frappe.get_doc("Address", address_id)

	try:
		address_doc.flags.ignore_permissions = True
		address_doc.delete()
	except Exception:
		frappe.throw(_("This address is linked to an existing order and can't be deleted."))


def validate_store_pickup(warehouse: str | None):
	if not frappe.get_cached_value("Commera Settings", "Commera Settings", "store_pickup_enabled"):
		frappe.throw(_("Store pickup is not available."))

	# Checkout only lists warehouses that have a Shop address, so one without is not a place to send a shopper.
	if warehouse not in get_pickup_warehouses() or not get_pickup_addresses([warehouse]):
		frappe.throw(_("Please select a valid pickup location."))


def update_delivery_charges(quotation, *, persist: bool = True):
	from commera.gift_cards.checkout import is_digital_only_doc

	apply_market_taxes(quotation, get_document_market(quotation), switched=False)
	if is_digital_only_doc(quotation):
		clear_delivery_option(quotation, recalculate=False)
		set_charges(quotation)
	elif quotation.custom_is_store_pickup:
		# A cart saved as a pickup before the owner switched pickup off must not reach payment as one.
		validate_store_pickup(quotation.custom_store)
		clear_pickup_charges(quotation)
		apply_plugin_fees(quotation)
	elif not reprice_selected_option(quotation):
		set_charges(quotation)
		validate_delivery_available(quotation)
	if persist:
		save_cart_quotation(quotation)
	else:
		with system_user_session(), skip_auto_item_price():
			refresh_code_discounts(quotation)
			from commera.gift_cards.redemption import allocate_gift_cards_on_quotation

			allocate_gift_cards_on_quotation(quotation)


def validate_delivery_available(quotation):
	if is_delivery_unavailable(quotation):
		# Not refuse_payment: the shopper can fix this, so it is no error to log.
		frappe.throw(
			_("We do not deliver to {0}. Please choose another address.").format(
				_(quotation.get_shipping_address().get("country"))
			),
			title=_("Delivery Not Available"),
		)
