---
name: storefront-content
description: Writes and changes the content of a Commera storefront - info pages such as About, Returns, Privacy, and FAQ, their search titles, and the header and footer menus with their links. Use when the user asks to add or edit a page or policy, to add, move, rename, or hide a menu or footer link, or to make, switch, or delete a whole menu. For colors, layout, and homepage sections, use commera-themes.
---

# Pages and menus

APIs are `commera.api.admin.` + the name, called with `call_api`. Reads run at once. Each write asks the user to approve it.

## Pages

| Task | API |
|---|---|
| List | `pages.get_pages(search, tab)`. `tab` is all, published, or unpublished. |
| One page | `pages.get_page(name)` |
| Create or change | `pages.save_page(name, ...)` with title, content (HTML), published, meta_title, meta_description, route |
| Delete | `pages.delete_page(name)` |

- Look for an existing page before you make one. `save_page` replaces the whole `content`, so read the page and change only the part asked for.
- To create, leave out `name`. To change, pass the `name` you read from `get_pages`. Leave out `route` to get it from the title. Do not change the route of a live page: old links would break.
- Use h2, p, ul, and a tags. No scripts, inline styles, or h1. The title is the heading.
- **Policies**: write from facts. The return period is in `settings.get_tab_settings(tab="checkout")`, delivery charges in `delivery_options.get_delivery_options()`, contact details in `settings.get_store_settings()`. Ask about the rest, such as who pays for return shipping. Never state a promise, certification, or legal claim the user did not give you. Say that a legal policy should be checked by someone qualified.
- Save it as a draft (`published` 0), show the text, and publish when the user agrees.

## Menus

| Task | API |
|---|---|
| Menus, with the live ones marked `in_use` | `menus.get_menus()` |
| One menu with its entries | `menus.get_editor_data(menu)` |
| Add a link | `menus.add_node(menu, parent, display_name, link_type, link_target)` |
| Rename or point it elsewhere | `menus.update_node(name, display_name, link_type, link_target)` |
| Move | `menus.move_node(name, to_parent, target_index)`. 0 is first. |
| Hide or show | `menus.set_visibility(name, visible)` |
| Delete | `menus.get_delete_preview(name)` counts what goes with it, then `menus.delete_node(name)` |

- Change the menu that is `in_use`. A Header menu has 3 levels, a Footer menu 2: column headings, then links. Put a footer link under the heading it fits, by passing that entry's `name` as `parent`.
- `link_type` and its `link_target`: Page (page name), Collection (collection `name`, from `catalog.list_collections()`), Product (item template), Item Group (list of categories), Brand, or URL (a path like `/products` or an https link). Leave both out for a heading.
- Prefer Page, Collection, and Product over URL. They keep working when the address changes.
- Publish a page before you link to it. An unpublished page gives the shopper an error.
- Hiding is safer than deleting. Offer it first.

### Whole menus

| Task | API |
|---|---|
| New menu | `menus.create_menu(title, menu_type)`. `menu_type` is Header or Footer. |
| Rename | `menus.rename_menu(name, title)` |
| Turn a header menu into a footer menu, or back | `menus.get_type_change_preview(name, menu_type)`, then `menus.set_menu_type(name, menu_type, move_entries_up)` |
| Show it on the store | `theme.save_theme_settings(theme, ...)` with `header_menu` or `footer_menu` set to the menu's `name`, beside `theme` |
| Delete | `menus.delete_menu(name)`, with all its entries |

- A new menu is not on the store. Add its entries first, then switch to it after the user agrees. `theme` is the `active_theme` from `theme.get_editor_data()`.
- A new Header menu starts with one entry, "Main menu". Read the menu before you add to it.
- When `entries_to_move` is above 0, a footer menu cannot hold the deepest entries. Set `move_entries_up` to 1 to move them up a level, after the user agrees.
- A menu that is `in_use` cannot be deleted. Switch the store to another one first.

Link the page's `url` from `get_page`, and `/commera/storefront/pages` or `/commera/storefront/menus`.
