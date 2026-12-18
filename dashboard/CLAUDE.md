# Commera dashboard — house law

Vue 3 (`<script setup>`) + `frappe-ui` SPA at `/commera`, talking only to `commera.api.admin.*`. Style: 2-space indent, single quotes, no semicolons, trailing commas, camelCase (`biome.json` and `.pre-commit-config.yaml` exclude `dashboard/`; never hand-edit generated `components.d.ts`).

Mechanical rules (API door `useAdminRead`/`useAdminAction`, no raw `fetch`/`useCall`/`createResource`, `errorMessage()` stripping, no Save button on `*Settings.vue`, `data/`/`ia/`/`utils/` boundaries, no static `style=`/hex/dynamic Tailwind/physical LTR classes/bare `TODO`, `@commera/admin` export contract, literal `__()` calls, and lockfile sync) are enforced by `python3 scripts/check_repo_rules.py`, `npm --prefix dashboard run test:unit`, and `scripts/check_comment_length.py`.

## Reuse first

Preference order: **frappe-ui (`https://ui.frappe.io/llms.txt`, `frappe-ui/list`) -> existing shared component -> new shared component -> local markup.**

Shared components and helpers already in `dashboard/src/`:
`AppPageHeader`, `PageBody` (`full`/`wide`/`narrow`/`form`), `ListPagination`, `EmptyState`, `StatusBadge`, `ResponsiveButton`, `BulkBar`, `Thumb`, `ReportHeader` + `ReportStats`, `SettingsFieldRows` + `SettingsFieldControl`, `IntegrationCard` / `IntegrationConfig`, `SwatchDot`, `money` / `shortDate` (`data/format.js`), `createAdminCaller` (`data/adminCaller.js`), `useSettingsAutosave` (`data/useSettingsAutosave.js`).

## Non-obvious traps

- **Never double-toast**: `useAdminRead` / `useAdminAction` (`data/api.js`) already toast errors via `errorMessage()` (`data/errors.js`). Pass `quiet: true` or use `attempt()` from `createAdminCaller` when handling refusals inline.
- **Settings autosave**: Commit one field on settle (blur/change, never per keystroke) with `useSettingsAutosave` (`adopt`, `set`, `commit`), never a whole draft object.
- **Flex clipping (`min-w-0`)**: `frappe-ui` shells give children `flex-1` without `min-w-0`, causing `overflow-hidden` ancestors to clip content. Add `min-w-0` with a brief why-comment when needed.
- **Icons**: Use [Commera soft icons](../docs/icons/icon.md) for core navigation. For utility controls use `<span class="lucide-<name> size-4" aria-hidden="true" />`; use `pluginIcon()` / `appIcon()` (`ia/plugins.js`) with `frappe-ui`'s `Icon` only when the icon may be a plugin logo.
- **UI taste**: Neutral gray palette (links use weight, not colour; colour encodes state only). Edit records in the same panel with a Back button, never a dialog opened from a dialog.
- **Optional fields**: Hide a field only if most merchants skip it. Put its button in the header of the section it opens and name the field ("Add cost", "Add weight and size"), never "More". One level only.
- **i18n**: New `__()` strings need an Arabic row in `commera/translations/ar.csv` (`bench commera check-translations` / `test_arabic_translations`). Admin language reloads the shell (not reactive).
- **Verify against a build**: The browser serves `commera/public/commera` + `commera/www/commera.html`. Run `npm --prefix dashboard run build` before any e2e or screenshot (`tests/e2e/check-build.js` rejects stale builds).
