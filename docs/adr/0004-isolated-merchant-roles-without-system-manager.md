---
status: accepted
---

# Isolated Merchant roles without System Manager or Desk

Hosted Merchants receive `Commera Admin` and `Website Manager` on their Store Site, never `System Manager`. ERPNext Desk (`/app`), Server Scripts, and Studio Custom Plugins are disabled on isolated Store Sites, and Storefront origins (`<slug>.<domain>`) block `/commera`, `/builder`, `/app`, and `commera.api.admin.*` at both the edge proxy and a Frappe `before_request` hook. Because Commera's onboarding normally gates setup behind `System Manager`, isolated Stores allow `Commera Admin` to trigger onboarding and execute ERPNext company setup through an elevated server-side setup path.

## Considered Options

- **Granting `System Manager` and relying only on edge path blocking**: Requires no onboarding permission changes, but any exposed API endpoint or Builder hook would execute with full Frappe superuser authority on a shared multi-tenant host.

## Consequences

- Merchants cannot run arbitrary Python, create Studio apps, or access Desk on shared hosting infrastructure.
- Store onboarding (`commera.api.admin.onboarding`) must run `run_store_setup` with explicit server-side permission elevation when the site is isolated, while keeping non-isolated sites gated on `System Manager`.
- Merchants needing full ERPNext Desk or custom server code migrate via Site export to dedicated hosting.
