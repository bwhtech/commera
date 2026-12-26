---
status: accepted
---

# Separate Control plane app with minimal opt-in hooks in Commera

The hosting Control plane (merchant signup, Store registry, PostgreSQL template provisioning, `/open/<slug>` SSO handoff, custom domain records, and edge configuration) lives in a standalone Frappe app (`commera_host`). Commera itself exposes only small, opt-in host hooks (`commera_dashboard_boot`, `commera_is_isolated`, and `commera_allow_isolated_onboarding`) that are inert when no hosting app is installed, mirroring `frappe/builder`'s `frappe-page` hook contract.

## Considered Options

- **Embedding the Control plane inside `commera`**: Fewer repositories initially, but couples multi-tenant SaaS operations, provisioning privileges, and Control plane UI into the open-source single-store e-commerce app.

## Consequences

- Self-hosted and Frappe Cloud Commera installations incur zero behavior change, schema bloat, or Control plane exposure.
- `commera_host` can implement both Commera's hooks and Frappe Builder's `builder_editor_boot` / `builder_is_isolated` hooks from one place.
