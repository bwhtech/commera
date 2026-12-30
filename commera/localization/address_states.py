import gettext
import re
import unicodedata
from collections import Counter

import frappe
import pycountry
from frappe import _
from frappe.utils.caching import site_cache

from commera.localization.digits import to_ascii_digits

INDIA = "India"
INDIA_EXCLUDED_STATES = ("Other Countries", "Other Territory")
PHONE_PATTERN = re.compile(r"\+(\d{1,4})\s+([\d\s().-]+)")


class AddressStateError(frappe.ValidationError):
	pass


def get_address_format(country: str | None) -> dict:
	code = get_country_code(country)
	states, state_type = get_states(country, code)
	return {
		"states": states,
		"state_label": get_state_label(state_type) if states else _("State"),
		"postcode_label": get_postcode_label(code),
	}


def get_state_label(state_type: str | None) -> str:
	labels = {
		"State": _("State"),
		"Province": _("Province"),
		"Emirate": _("Emirate"),
		"Region": _("Region"),
		"Governorate": _("Governorate"),
		"County": _("County"),
	}
	return labels.get(state_type) or _("Region")


def get_postcode_label(code: str | None) -> str:
	return {"in": _("PIN code"), "us": _("ZIP code")}.get(code) or _("Postcode")


def get_country_code(country: str | None) -> str | None:
	return frappe.get_cached_value("Country", country, "code") if country else None


@site_cache(maxsize=256)
def get_states(country: str | None, code: str | None) -> tuple[list[str], str | None]:
	if country == INDIA and "india_compliance" in frappe.get_installed_apps():
		from india_compliance.gst_india.constants import STATE_NUMBERS

		return sorted(state for state in STATE_NUMBERS if state not in INDIA_EXCLUDED_STATES), "State"
	if not code:
		return [], None
	subdivisions = [
		subdivision
		for subdivision in pycountry.subdivisions.get(country_code=code.upper()) or []
		if subdivision.parent_code is None
	]
	if not subdivisions:
		return [], None
	english = gettext.translation("iso3166-2", pycountry.LOCALES_DIR, languages=["en"], fallback=True)
	state_type = Counter(subdivision.type for subdivision in subdivisions).most_common(1)[0][0]
	states = {get_plain_name(english.gettext(subdivision.name)) for subdivision in subdivisions}
	return sorted(states), state_type


def get_plain_name(name: str) -> str:
	name = re.sub(r"\s*\[.*?\]", "", name)
	name = unicodedata.normalize("NFKD", name)
	name = "".join(character for character in name if not unicodedata.combining(character))
	return name.replace("\u2018", "").replace("\u2019", "").strip().strip("'")


def normalize_state(country: str | None, state: str | None) -> str | None:
	if not state or not (state := state.strip()):
		return state
	states, _state_type = get_states(country, get_country_code(country))
	if not states:
		return state
	key = get_plain_name(state).casefold()
	for known_state in states:
		if get_plain_name(known_state).casefold() == key:
			return known_state
	frappe.throw(
		_("{0} is not a state of {1}. Choose one from the list.").format(state, _(country)),
		AddressStateError,
	)


def normalize_phone(phone: str | None) -> str | None:
	phone = to_ascii_digits(phone)
	if not phone or not (match := PHONE_PATTERN.fullmatch(phone.strip())):
		return phone
	digits = re.sub(r"\D", "", match.group(2)).lstrip("0")
	return f"+{match.group(1)} {digits}" if digits else ""


def get_phone_countries() -> list[dict]:
	from commera.customers.addresses import get_country_list

	countries = [
		{"name": country["name"], "title": _(country["name"]), "code": country["code"], "isd": country["isd"]}
		for country in get_country_list()
		if str(country["isd"]).startswith("+")
	]
	return sorted(countries, key=lambda country: country["title"])
