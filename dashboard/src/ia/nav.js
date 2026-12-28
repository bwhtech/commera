import { canUseFlow, isAdmin } from '../data/boot'
import { __ } from '../data/translation'
import { FlowIcon } from './moduleIcons'
import { CORE_SECTIONS } from './navItems'
import { pluginNavItems } from './plugins'
import { search } from './search'

const ITEM = {
  search: {
    label: __('Search'),
    icon: 'lucide-search',
    shortcut: 'Mod+K',
    onClick: () => (search.open = true),
  },
  flow: {
    label: __('Flow'),
    icon: FlowIcon,
    shortcut: 'Mod+I',
    onClick: () => window.flow?.toggle(),
  },
}

const [primary, ...groupedSections] = CORE_SECTIONS
const [home, ...dailyItems] = primary.items
const coreSections = [
  { ...primary, items: [home, ITEM.search, ...(canUseFlow ? [ITEM.flow] : []), ...dailyItems] },
  ...groupedSections,
]

const pluginItems = pluginNavItems()

// Installed plugins sit in their own section after the core ones, which only shows when it has rows.
const pluginSections = pluginItems.length ? [{ id: 'plugins', label: __('Plugins'), items: pluginItems }] : []

export const sections = isAdmin ? [...coreSections, ...pluginSections] : pluginSections

// SidebarItem only matches exact routes. Use the longest matching path for detail pages
// and map unlisted tools to their parent sections.
const ALIASES = {
  '/pricing': '/products',
  '/inventory/adjustments': '/inventory',
}

function flatten(items) {
  return items.flatMap((item) => [item, ...(item.children ?? [])])
}

export function activeNavTarget(path, groups = sections) {
  path = ALIASES[path] ?? path
  const targets = groups.flatMap((group) => flatten(group.items).map((item) => item.to)).filter(Boolean)
  return targets
    .filter((to) => (to === '/' ? path === '/' : path === to || path.startsWith(`${to}/`)))
    .sort((a, b) => b.length - a.length)[0]
}

// The product this dashboard is; the store it manages is named in Settings.
export const productName = 'Commera'
