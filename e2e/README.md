# Commera e2e

Playwright suite (`@playwright/test`) against a store seeded by `commera.tests.e2e_support.seed`. Separate `package.json` so Playwright stays out of `dashboard/package-lock.json`.

## External devbox runbook

Run Playwright on the same host as the bench (`lib/bench.ts` shells out to `bench`):

```bash
cd ~/frappe-bench
bench new-site e2e.localhost --admin-password admin --install-app erpnext
bench --site e2e.localhost install-app commera && bench --site e2e.localhost migrate
bench --site e2e.localhost set-config allow_tests 1
bench --site e2e.localhost execute commera.tests.e2e_support.seed

# Node does not resolve *.localhost like Chrome does.
echo "127.0.0.1 e2e.localhost" | sudo tee -a /etc/hosts
# Dedicated port avoids default_site intercepting port 8000.
bench --site e2e.localhost serve --port 8001 &

cd apps/commera/e2e && npm ci && npx playwright install chromium
COMMERA_BASE=http://e2e.localhost:8001 npx playwright test --project smoke
```

## Traps & contracts

- **Never point at `commera-demo.localhost`** — journeys mutate gateway and store settings.
- **Test-only helpers**: `commera/tests/e2e_support.py` refuses to run unless `allow_tests` is enabled in site config.
- **Cleanup contract**: Name created rows `E2E-<runid>-...` via `e2eName()` and register `useCleanup()`. Archive products (`disabled: 1`) instead of deleting; move items out of collections before deleting; disable shopper `User`s instead of deleting (deleting cascades `Contact` and `Customer`).
- **Fulfilment helpers**: `lib/fulfilment.ts` fulfils an order the way ERPNext does (Delivery Note from the Sales Order), waits for the status a background job sets, finds return notes, credit notes and refunds, and `retireOrder` cancels them in dependency order.
- **Env overrides**: `COMMERA_BASE`, `COMMERA_FRESH_BASE`, `COMMERA_SITE`, `COMMERA_BENCH`, `COMMERA_ADMIN_PASSWORD`, `COMMERA_MERCHANT_EMAIL`, `COMMERA_MERCHANT_PASSWORD`, `COMMERA_RUN_ID`.
- **CI**: `.github/workflows/e2e.yml` runs nightly at 03:00 IST on `develop`, on PRs with the `e2e` label or `e2e/` edits, and via `workflow_dispatch`. Inspect traces with `npx playwright show-trace`.
