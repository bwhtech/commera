---
name: custom-plugins
description: Build a custom plugin for the Commera dashboard, a small tool or report that shows in the sidebar's Plugins section. Use when the user asks to add a plugin, tool, tracker, report, or page to their Commera dashboard, or to change, share, hide, or remove a custom plugin.
---

# Custom plugins

A custom plugin puts a Studio app in the Commera dashboard. It is two things:

- a `Studio App` with its `Studio Page` records: what the user sees
- a `Commera Custom Plugin` record that links to the app: its name, its icon, and who sees it

A Studio app belongs to at most one custom plugin.

Load the `studio-app-building` skill before you write a page, and the `commera` skill before you read or change store data.

## Check first

1. `describe("Studio App")` must show `publish_as_island`. Without it, this site's Frappe is too old for custom plugins. Say so and stop.
2. The user needs create access to `Studio App` and `Commera Custom Plugin`, which means the System Manager role, or the Studio User role with a Commera role. Never grant a role yourself: a plugin's code runs in the session of whoever opens it.
3. Read `Commera Custom Plugin`. If one already does the job, change its Studio app instead of making another.

## Build it

1. Agree on the pages and the data with the user. One page is often enough.
2. Create the `Studio App` with `app_title`, a lowercase `app_name` with hyphens, `publish_as_island` 1, and `show_on_desktop` 0. Set `route` to `plugin-<app_name>`: the route is an address on the store's own website, so a plain word such as `returns` could take over a store page.
3. Create each `Studio Page`, one in each call. The first page you create becomes the app's home page.
4. Create the plugin record:

   ```json
   {"title": "Returns tracker", "icon": "repeat", "studio_app": "returns-tracker"}
   ```

   `icon` is one of the names in `commera/commera/sdk/plugin_icons.json`.
5. Until the app is published, the plugin is a draft that shows only in Settings > Plugins. Give the user the preview at `/dev/<route>` and ask before you publish.
6. Publish with `run_action("Studio App", [<app>], "publish_app")`. The plugin can't go live without a build. If the result has a `build_error`, fix the cause and publish again. Only a System Manager can read the Error Log it names, so ask one for it if you can't. An app whose pages hold only plain HTML elements isn't built, and no error says so: give it at least one component, such as a `TextBlock`, or a page script.
7. Tell the user to reload the dashboard. The sidebar updates on the next page load.

## Pages inside the dashboard

- Commera draws the sidebar and the page header. The header shows the page's title. Don't add a sidebar, a top bar, or a heading that repeats the title.
- The sidebar lists each published page by `page_title`, home first. With one page, it shows only the plugin.
- A page with a route parameter, such as `/returns/:name`, isn't listed. Open it from another page.
- Link to a dashboard page with a plain link such as `/commera/orders/<sales_order>`. It opens without a reload.
- Inside the plugin, move with the page script's `router`, never with a full address.
- Data loads with the viewer's own permissions. Commera Users can read little of the store, so check what a shared page needs.
- To keep new records, the plugin needs a DocType. Ask before you create one.

## Link an app that exists

Create the plugin record with the app's name in `studio_app`. Commera turns on `publish_as_island` and rebuilds the published pages, which takes a minute. An app exported to a Frappe app is refused unless `publish_as_island` is already on, because it can't change on a live site.

## Change it

Update the `Commera Custom Plugin` record:

| Task | Field |
|---|---|
| Rename it, or change its icon | `title`, `icon`. Its address stays the same. |
| Share it with Commera Users | `share_with_users` 1. By default only Commera Admins and System Managers see it. |
| Hide pages from the sidebar | `hidden_pages`, a list of `Studio Page` names. It replaces the old list. A hidden page still opens by address. |
| Turn it off | `enabled` 0 |

`studio_app` can't change after the record is created. Edit the pages in Studio or with the `studio-app-building` skill, then publish the app again.

Turning a plugin off, or not sharing it, only hides it from the dashboard. The published app keeps its own address, which any logged-in user can open. Say so if the user hides a plugin to protect data, and use record permissions for that.

To remove a plugin, delete its `Commera Custom Plugin` record. The Studio app stays, and it can be linked again. Delete the app only when the user asks for that too.

## Links

- The plugin: `/commera/plugins/custom/<plugin>`
- Its settings: `/commera/settings/plugins`
- The app in Studio: `/studio/app/<studio_app>`
