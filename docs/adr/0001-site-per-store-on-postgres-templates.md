---
status: accepted
---

# Site-per-store tenancy on PostgreSQL template databases

Each hosted Store runs as an isolated Frappe Site (its own database and files directory) on a shared bench backed by PostgreSQL, provisioned on demand via `CREATE DATABASE ... WITH TEMPLATE` from a frozen, pre-migrated Template site (Frappe, ERPNext, Builder, and Commera installed, without an ERPNext Company yet). After claiming a Store, Commera's onboarding creates the Merchant's chosen Store Name, Country, Currency, Warehouse, and Company.

## Considered Options

- **SQLite per Store**: Blocked on open ERPNext SQLite gaps (`frappe/erpnext#56443`) and MariaDB/PostgreSQL SQL syntax in Commera.
- **MariaDB with `clone-site` / pre-warmed pool**: Works, but logical dump-and-restore takes several seconds per Store and requires maintaining an idle warm pool.
- **Shared single-database multi-tenancy**: Would require rewriting ERPNext and Commera queries with tenant scoping and forfeits clean per-Store export.

## Consequences

- Store creation takes hundreds of milliseconds on PostgreSQL `FILE_COPY` template cloning without holding idle pre-warmed databases.
- Commera's SQL must remain PostgreSQL-compatible (no unguarded MariaDB-only syntax such as `STRAIGHT_JOIN`, `IF()`, or `FIND_IN_SET`).
- Any hosted Store can later be exported and moved to dedicated hosting or Frappe Cloud as a standard Frappe Site backup.
