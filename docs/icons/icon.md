# Commera soft icons

Use the [shared SVG sprite](../../commera/public/icons/module-icons.svg) for core navigation in the merchant dashboard and Commera’s Frappe Desk sidebars. Each icon uses a rounded outline, a faint fill, and a small accent. The host supplies the color and size, so the same drawing works in both themes.

![Commera’s 18 soft icons with their symbol names in the light theme](https://gist.githubusercontent.com/NagariaHussain/70cbe1452ca1dd93a8d6e11d40b6c759/raw/7e57d816c26b9db70d1be9c23c2714086515d20b/light.png)

[View the dark theme](https://gist.githubusercontent.com/NagariaHussain/70cbe1452ca1dd93a8d6e11d40b6c759/raw/0c8199411fb99e09bce75f8d4941655c2b03721c/dark.png) · [See the 26 upstream soft icons](https://gist.githubusercontent.com/NagariaHussain/70cbe1452ca1dd93a8d6e11d40b6c759/raw/f4b939a800ebd65546fb97ae6db4c0aba628065b/reference.png)

## Draw a new icon

1. **Start on a 24 × 24 grid.** Aim for an 18–20 unit silhouette. Leave about 2–3 units of margin and check the outline at 16 px. Narrow objects can use more padding on the sides.
2. **Give the outline one recognizable shape.** Use a 1.5 unit stroke, rounded caps and joins, and a 1.5–2.5 unit radius for large corners. The shopping bag reads from its handle, the coupon from its notches.
3. **Choose the detail that distinguishes it.** A check identifies Orders. The perforation identifies the tear-off stub in Discounts. The star distinguishes Reviews from chat. Keep small details far enough apart to survive the 16 px sidebar.
4. **Use inherited color.** Apply one of the classes below to each shape. Leave simple lines unclassified to inherit the full outline. For a hole, leave the background visible. For a secondary line, use the accent opacity.
5. **Keep the drawing still.** Let the host row handle hover, focus, and selection. Check that the icon reads in its resting state, with no background tile or label.

| Class | Paint | Example |
| --- | --- | --- |
| `soft-icon` | On the symbol, no fill, rounded `currentColor` stroke | Every icon |
| `soft-body` | Outline and 10% fill | Bag, ticket, box |
| `soft-layer` | 10% fill without outline | Area under the trend line |
| `soft-accent` | 50% fill without outline | Review star, parcel tape |
| `soft-accent-line` | 50% stroke | Order check, shipping label |

The defaults are `--soft-stroke: 1.5`, `--soft-tint: 0.1` and `--soft-accent: 0.5`. Desk supplies these rules in [Frappe’s icon stylesheet](https://github.com/frappe/frappe/blob/5ee943af516382f56d3e8f82a6c59423c1718731/frappe/public/scss/common/icons.scss#L66-L94). The dashboard mirrors them in [App.vue](../../dashboard/src/App.vue).

### Example · Orders

The handle inherits the outline. The bag has the light body fill and the check uses a quieter stroke.

```svg
<symbol id="icon-commera-orders-soft" viewBox="0 0 24 24" class="soft-icon">
  <path d="M8.25 8V6.25a3.75 3.75 0 0 1 7.5 0V8"/>
  <path class="soft-body" d="M6.25 7.75h11.5a2 2 0 0 1 2 1.82l.8 9A2 2 0 0 1 18.56 20.75H5.44a2 2 0 0 1-1.99-2.18l.8-9a2 2 0 0 1 2-1.82Z"/>
  <path class="soft-accent-line" d="m9 14 2 2 4-4"/>
</symbol>
```

## Connect the icon

Add one `<symbol>` with a unique `icon-commera-<name>-soft` ID to the sprite. Its outer SVG stays hidden. Use `<use>` to display an individual drawing.

| Where | How to reference Orders |
| --- | --- |
| Dashboard | `icon: moduleIcon('orders')` |
| Frappe Desk sidebar or dock | `"icon": "commera-orders-soft"` or `"header_icon": "commera-orders-soft"` |
| Inline SVG | `<svg class="icon icon-rail" aria-hidden="true"><use href="#icon-commera-orders-soft"/></svg>` |

**Dashboard.** [App.vue](../../dashboard/src/App.vue) loads the local sprite once for both layouts. [moduleIcon](../../dashboard/src/ia/moduleIcons.js) returns a Vue component for frappe-ui. Set it in [navItems.js](../../dashboard/src/ia/navItems.js) to cover the sidebar, mobile navigation, and search. Shipping uses the same component in [settings search](../../dashboard/src/ia/settings.js) and the [settings dialog](../../dashboard/src/components/settings/AppSettingsDialog.vue). Keep plugin logos and utility controls independent.

**Desk.** [hooks.py](../../commera/hooks.py) registers the sprite through `app_include_icons`. The shipped modules use `storefront`, `discounts`, `shipping`, and `themes` for their header icons. A [Dock row override](https://github.com/frappe/frappe/blob/5ee943af516382f56d3e8f82a6c59423c1718731/frappe/public/js/frappe/ui/sidebar/sidebar.js#L4-L13) takes precedence. Give the button or link an accessible name and hide the decorative SVG from screen readers.

## Check the result

Compare the dashboard in light and dark mode, the collapsed rail, and the Desk sidebar. Check shapes at 16 px in the sidebar and search, 20 px in the mobile More menu, 22 px in a Desk dock tile, and 24 px in the mobile tab bar.

![Expanded dashboard sidebars in light and dark mode, collapsed dashboard rail, and Commera Ecommerce sidebar in Desk](https://gist.githubusercontent.com/NagariaHussain/70cbe1452ca1dd93a8d6e11d40b6c759/raw/414c5e2d873510e90c204d29ed3410fcada4034d/rails.png)

![Mobile navigation showing Home, Orders, Products, Customers, and More](https://gist.githubusercontent.com/NagariaHussain/70cbe1452ca1dd93a8d6e11d40b6c759/raw/8a1405ff22869ba9bcc1220c045cc0ea68580a93/mobile.png)

Run `npm --prefix dashboard run test:unit` and `npm --prefix dashboard run build` before browser verification. For Desk changes, sync the sidebar documents and run `pilot frappe --site <site> run-tests --module commera.tests.test_desk_sidebars`.

## Upstream references

The reference sheet shows every soft symbol from [ERPNext](https://github.com/frappe/erpnext/blob/0f7cd66afa9b13cc5ce9d47e5a5743527c335073/erpnext/public/icons/module-icons.svg) and [Frappe](https://github.com/frappe/frappe/blob/5ee943af516382f56d3e8f82a6c59423c1718731/frappe/public/icons/module-icons.svg). ERPNext ships 12, including the hidden CRM and Support entries, and the unassigned Portal user symbol. Frappe ships 14. Look at Storefront for adjoining shapes, Contacts for a small accent, and Integrations for an open line joining two tinted bodies.

![Twelve ERPNext and fourteen Frappe soft icons, labeled by module and symbol name](https://gist.githubusercontent.com/NagariaHussain/70cbe1452ca1dd93a8d6e11d40b6c759/raw/f4b939a800ebd65546fb97ae6db4c0aba628065b/reference.png)
