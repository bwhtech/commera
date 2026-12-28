"""Fail when a UI string has no Arabic translation. Needs a bench environment, but no site."""

import sys

from commera.localization.untranslated import check_translations

problems = check_translations("ar")
for problem in problems:
	print(f"::error::{problem}")
if problems:
	print("Add each string to commera/translations/ar.csv.")
	sys.exit(1)
print("Every string has an Arabic translation.")
