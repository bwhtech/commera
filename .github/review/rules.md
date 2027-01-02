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

## Errors & diagnostics

- Categorize errors cleanly: malformed user input raises `ValidationError` (use `commera.platform.validation.parse_json_arg` instead of unchecked `frappe.parse_json`), auth failures raise `AuthenticationError`/`PermissionError`, missing records raise `DoesNotExistError`, and rate limits raise `TooManyRequestsError`.
- Provide context and actionable next steps: echo offending identifiers (without leaking secrets, tokens, or account existence), distinguish specific refusal reasons instead of generic fallbacks, and name failed items in batch operations.
- Repackage ERPNext, gateway, and transport exceptions at the shopper and merchant interface; never leak raw tracebacks, HTML markup, or merchant setup copy to shoppers.
- Keep diagnostic chains intact: never catch bare `Exception` without logging structured context (`reference_doctype`, `reference_name`) or re-raising, and commit failure audit rows before raising if the request rolls back.
- Shift left: validate preconditions before irreversible side effects (especially before capturing payment), and keep user drafts intact when inline saves fail.

## Dashboard & PR

- Dashboard changes follow `dashboard/CLAUDE.md`.
- `closes #N` only when every issue requirement ships; otherwise `refs #N`. `chore` is wrong for production changes. UI changes need a screenshot in the PR description (never committed to git).

## Do not flag

- Anything Ruff, Biome, `scripts/check_repo_rules.py`, `scripts/check_comment_length.py`, or `commitlint` already checks.
- Pre-existing defects on untouched lines (list under "Deferred" unless the PR worsens them), or hypothetical bugs without a concrete input.
