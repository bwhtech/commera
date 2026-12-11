# Commera review rules

Cite rules by heading (e.g. `rules.md, Permissions`). A finding outside these rules is must-fix only with a concrete failing input.

Mechanical rules (`frappe.db.sql`, `get_doc` in loops, `json.loads`, `@rate_limit` on `allow_guest`, `no_cache` in `commera/www/`, `frappe.enqueue` reserved-kwarg collisions, `{"success": True}` envelopes, dashboard API/styling/i18n/lockfile/plugin-api rules, and blocked plans/media) are enforced by `python3 scripts/check_repo_rules.py` and `commitlint`.

## Permissions & jobs

- `ignore_permissions=True` needs a reason verifiable in the adjacent code.
- A GET endpoint never writes state; writes are POST.
- Shopper records are scoped with `owner == frappe.session.user` in the query (house pattern — do not ask for `has_permission` on top, and do not widen to staff).
- Publish and enqueue calls that depend on a newly inserted document must run after commit (`enqueue_after_commit=True`).

## Code & tests

- Full-word identifiers (`sales_order`, not `so`); one verb per meaning (`get`, `set`, `add`, `save`, `remove`, `format`, `refresh`, `reset`); reuse framework/codebase utilities before writing a new helper.
- Behaviour changes require a real-DB test through the real path; do not ask for unit tests of trivial helpers or config.

## Dashboard & PR

- Dashboard changes follow `dashboard/CLAUDE.md`.
- `closes #N` only when every issue requirement ships; otherwise `refs #N`. `chore` is wrong for production changes. UI changes need a screenshot in the PR description (never committed to git).

## Do not flag

- Anything Ruff, Biome, `scripts/check_repo_rules.py`, `scripts/check_comment_length.py`, or `commitlint` already checks.
- Pre-existing defects on untouched lines (list under "Deferred" unless the PR worsens them), or hypothetical bugs without a concrete input.
