/** Menus split by type in the order of `types`, with empty groups left out. */
export function groupMenus(menus, types, search = '') {
  const needle = search.trim().toLowerCase()
  return types
    .map(({ label, value }) => ({
      label,
      type: value,
      menus: menus.filter((menu) => menu.menu_type === value && menu.title.toLowerCase().includes(needle)),
    }))
    .filter((group) => group.menus.length)
}

/** The menu to open when none is picked: the last one opened, then the live header, then the first listed. */
export function pickDefaultMenu(menus, types, lastOpened) {
  const listed = groupMenus(menus, types).flatMap((group) => group.menus)
  return listed.find((menu) => menu.name === lastOpened) ?? listed.find((menu) => menu.in_use) ?? listed[0] ?? null
}
