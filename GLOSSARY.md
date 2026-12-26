# Glossary

## Plugins

**Plugin**: anything that extends the Commera dashboard.

**App plugin**: a plugin that comes with an installed Frappe app.

**Custom plugin**: a plugin built on the site. It links to exactly one Studio app, and a Studio app belongs to at most one custom plugin.

## Hosted stores

**Control plane**: the central host that manages merchant accounts, store lifecycle, domains, and routing.
_Avoid_: master site, portal

**Store**: a hosted merchant shop backed by one isolated Frappe site.
_Avoid_: tenant, workspace, site (in user-facing copy)

**Site**: the underlying Frappe site (database and files) backing either the control plane or a single store.

**Storefront**: the public shopping origin where shoppers browse and check out.
_Avoid_: live site, frontend

**Merchant**: an account holder or team member who owns or manages one or more stores.
_Avoid_: tenant user, admin user

**Shopper**: a buyer browsing or checking out on a storefront.
_Avoid_: end user, visitor

**Slug**: the URL-safe, renameable store handle used in its storefront subdomain and mounted admin path.
_Avoid_: subdomain (when referring to the mount path), handle

**Template site**: a frozen, pre-migrated site without an ERPNext company whose database and files are cloned to create a new store.
_Avoid_: golden site, base site
