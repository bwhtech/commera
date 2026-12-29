import { isAdmin } from '../data/boot'
import { searchItem, sections } from './nav'
import { NAV_ITEMS } from './navItems'

const PLUGIN_TAB_LIMIT = 4

// Staff who see only plugins have no core pages and no search, so their first plugin pages take the tabs.
export const phoneTabs = isAdmin
  ? [NAV_ITEMS.home, NAV_ITEMS.orders, searchItem, NAV_ITEMS.products]
  : sections.flatMap((section) => section.items).filter((item) => item.to).slice(0, PLUGIN_TAB_LIMIT)
