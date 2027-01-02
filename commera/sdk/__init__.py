import importlib
from contextlib import contextmanager

import frappe
from frappe import _

API_VERSION = 1
STORE_ORDER_TYPE = "Shopping Cart"
MODULES = (
	"account",
	"auth",
	"back_in_stock",
	"cart",
	"catalog",
	"discounts",
	"format",
	"gift_cards",
	"orders",
	"shop",
	"checkout",
	"wishlist",
)

__all__ = ["API_VERSION", "STORE_ORDER_TYPE", "as_plugin_user", *MODULES]


@contextmanager
def as_plugin_user(app: str):
	"""Act as Commera's plugin user, which holds every desk role, for a caller with no session of its own
	such as a guest webhook. The only way an app escalates through the SDK."""
	from commera.platform.session import system_user_session
	from commera.plugins.user import PLUGINS_USER, is_plugin_user_ready

	if app not in frappe.get_installed_apps():
		frappe.throw(_("{0} is not an installed plugin.").format(app), frappe.ValidationError)

	if not is_plugin_user_ready():
		frappe.throw(
			_("Plugins are paused. The user {0} is turned off, or Commera did not make it.").format(
				PLUGINS_USER
			),
			frappe.PermissionError,
		)

	with system_user_session(PLUGINS_USER):
		yield


def __getattr__(name: str):
	# Loaded on first use: commera.events.delivery imports this package, and every module here imports it back.
	if name in MODULES:
		return importlib.import_module(f"{__name__}.{name}")
	raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
