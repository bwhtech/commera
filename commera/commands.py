import os
from pathlib import Path

import click
from frappe.commands import get_site, pass_context


@click.group("commera")
def commera_commands():
	"""Commera tools for plugins that extend the Commera dashboard."""


# Run from the bench folder, bench skips the app name "commera" and runs its own `bench init` instead.
@commera_commands.command("init")
@click.option("--skip-install", is_flag=True, default=False, help="Do not run yarn install in the app")
def init(skip_install: bool):
	"""Set up the app you are in as a Commera plugin that adds pages, cards, actions and settings to the Commera dashboard."""
	scaffold = get_current_app_scaffold()
	for change, path in scaffold.save(install=not skip_install):
		click.echo(f"{change:<8} {path}")

	click.secho("Next: run yarn dev in apps/commera/dashboard, then open /commera on port 8080", fg="green")
	click.echo(f"For production: bench build --app {scaffold.app}")


@commera_commands.command("add")
@click.argument("kind")
@click.argument("name", required=False)
@click.option(
	"--detail", is_flag=True, default=False, help="With a page, also add [...id].vue for one record's view"
)
def add(kind: str, name: str | None, detail: bool):
	"""Add one starter placement to the plugin you are in: page, order-card, product-card, customer-card,
	order-action, product-action, customer-action, settings or command."""
	scaffold = get_current_app_scaffold()
	for change, path in scaffold.add_place(kind, name, detail):
		click.echo(f"{change:<8} {path}")
	click.secho(
		"A running yarn dev in apps/commera/dashboard picks it up; otherwise run bench build --app "
		+ scaffold.app,
		fg="green",
	)


@commera_commands.group("theme")
def theme():
	"""Storefront themes in the app you are in."""


@theme.command("new")
@click.argument("name")
@click.option(
	"--type",
	"theme_type",
	type=click.Choice(["sections", "classic"]),
	required=True,
	help="sections: pages built from sections/ and layouts/; classic: hardcoded pages/ and components/",
)
@click.option(
	"--parent",
	help="Shop Theme to inherit from: Shop Base Theme or one of the same type. "
	"A sections theme without one starts as a copy of the theme ticked Use as Starter; "
	"a classic theme without one inherits from Shop Base Theme",
)
@click.option("--app", help="App to add the theme to, instead of the app you are in")
@pass_context
def new_theme(context, name: str, theme_type: str, parent: str | None, app: str | None):
	"""Add a storefront theme to an app and create its Shop Theme record."""
	import frappe

	from commera.scaffold.theme import ThemeScaffold

	scaffold = get_current_app_scaffold(ThemeScaffold, app)
	site = get_site(context)
	frappe.init(site)
	frappe.connect()
	try:
		if "commera" not in frappe.get_installed_apps():
			raise click.ClickException(
				f"commera is not installed on {site}. Run `bench --site {site} install-app commera` first."
			)
		installed = scaffold.is_installed()
		if theme_type == "classic" and not parent:
			parent = "Shop Base Theme"
		for change, path in scaffold.add_theme(name, theme_type.title(), parent):
			click.echo(f"{change:<8} {path}")
		frappe.db.commit()  # nosemgrep
	finally:
		frappe.destroy()

	if installed:
		click.secho(
			f"Next: set Active Theme to {name} in Shop Theme Settings, then open your store", fg="green"
		)
	else:
		click.secho(
			f"Next: bench --site {site} install-app {scaffold.app} creates the Shop Theme record", fg="green"
		)


@commera_commands.group("shipping-provider")
def shipping_provider():
	"""Shipping carriers in the app you are in."""


@shipping_provider.command("new")
@click.argument("label")
@click.option("--app", help="App to add the carrier to, instead of the app you are in")
def new_shipping_provider(label: str, app: str | None):
	from commera.scaffold.shipping_provider import ShippingProviderScaffold

	scaffold = get_current_app_scaffold(ShippingProviderScaffold, app)
	for change, path in scaffold.add_shipping_provider(label):
		click.echo(f"{change:<8} {path}")
	click.secho(
		"Next: implement get_rates, then bench --site <site> migrate. See ShippingProviderBase in commera/shipping/base_class.py.",
		fg="green",
	)


@commera_commands.command("check-translations")
@click.option("--lang", default="ar", show_default=True, help="Language code of the translation file")
def check_translations(lang: str):
	"""List missing or broken translations in the starter theme, SDK, API, packages and dashboard.
	Exits with 1 when commera/translations/<lang>.csv needs a fix."""
	from commera.localization.untranslated import check_translations, get_messages

	problems = check_translations(lang)
	for problem in problems:
		click.echo(str(problem))
	total = len(get_messages())
	if problems:
		click.secho(f"{len(problems)} of {total} strings need a fix in {lang}.csv", fg="red")
		raise SystemExit(1)
	click.secho(f"All {total} strings are translated in {lang}.csv", fg="green")


@commera_commands.command("check-plugins")
@click.option("--app", help="Check only one plugin app")
@pass_context
def check_plugins(context, app: str | None):
	"""Validate installed Commera plugins, hooks, and built manifests without running a full migrate."""
	import frappe

	from commera.plugins.registry import clear_registry_cache, get_plugin_entries
	from commera.plugins.validation import validate_plugins

	site = get_site(context)
	frappe.init(site)
	frappe.connect()
	try:
		clear_registry_cache()
		validate_plugins()
		problems = get_plugin_entries()["problems"]
		if app:
			problems = [problem for problem in problems if problem["app"] == app]
		for problem in problems:
			click.secho(f"{problem['app']}: {problem['message']}", fg="red")
		if problems:
			raise SystemExit(1)
		click.secho("All Commera plugin checks passed.", fg="green")
	finally:
		frappe.destroy()


@commera_commands.group("payment-gateway", help="Payment gateways: a connector and the settings it reads.")
def payment_gateway():
	pass


@payment_gateway.command(
	"new",
	help="Add a gateway to the bwh_payments_core repo or the app you are in. "
	"Anywhere else, create an app for it.",
)
@click.argument("label")
@click.option("--app", help="App to add the gateway to, instead of the app you are in")
@click.option("--app-name", help="Name of the app to create, when run outside any app")
def new_payment_gateway(label: str, app: str | None, app_name: str | None):
	from frappe.utils import get_bench_path

	from commera.scaffold.payment_gateway import get_payment_gateway_scaffold

	scaffold = get_payment_gateway_scaffold(
		label,
		Path(os.environ.get("PWD") or os.getcwd()),
		Path(get_bench_path()) / "apps",
		app,
		app_name,
	)
	for change, path in scaffold.add_payment_gateway(label):
		click.echo(f"{change:<8} {path}")
	click.secho(scaffold.next_step, fg="green")


def get_current_app_scaffold(scaffold_class=None, app=None):
	from frappe.utils import get_bench_path

	from commera.scaffold import AppScaffold, get_app_from_folder

	apps_path = Path(get_bench_path()) / "apps"
	# bench runs every command from sites/, so only $PWD still says which app folder the user is in.
	return (scaffold_class or AppScaffold)(
		app or get_app_from_folder(Path(os.environ.get("PWD") or os.getcwd()), apps_path), apps_path
	)


commands = [commera_commands]
