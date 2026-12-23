import { openAddProduct } from '../data/addProduct.js'
import { canBuildCustomPlugins } from '../data/boot.js'
import { __ } from '../data/translation.js'
import { createRoute } from '../utils/useCreateQuery.js'
import { openSettings } from './settingsRoute.js'

export const EXTRA_DESTINATIONS = [
  { section: 'catalog', label: __('Adjustments'), icon: 'lucide-clipboard-list', to: '/inventory/adjustments', keywords: ['stock', 'inventory', 'history'] },
  { section: 'catalog', label: __('Bulk edit prices'), icon: 'lucide-indian-rupee', to: '/pricing', keywords: ['price', 'margin', 'reprice'] },
]

function goTo(item, suffix) {
  return { id: `go:${item.to}`, label: item.label, icon: item.icon, keywords: item.keywords ?? [], suffix, to: item.to }
}

export function navigationCommands(sections) {
  const coreSections = sections.filter((section) => section.id !== 'plugins')
  const destinations = coreSections.flatMap((section) =>
    section.items.flatMap((item) => {
      if (item.children) return item.children.filter((child) => child.to).map((child) => goTo(child, item.label))
      return item.to ? [goTo(item, section.label)] : []
    }),
  )
  if (!coreSections.length) return destinations
  const extras = EXTRA_DESTINATIONS.map((item) =>
    goTo(item, coreSections.find((section) => section.id === item.section)?.label),
  )
  return [...destinations, ...extras]
}

const CREATE_KEYWORDS = ['new', 'create', 'add']

export const CREATE_COMMANDS = [
  { id: 'new-product', label: __('Add new product'), keywords: ['item', 'listing'], run: openAddProduct },
  { id: 'new-collection', label: __('Add new collection'), keywords: ['category', 'group'], to: createRoute('/collections') },
  { id: 'new-discount', label: __('Add new discount'), keywords: ['coupon', 'code', 'promo', 'offer'], to: createRoute('/discounts') },
  { id: 'new-automation', label: __('Add new automation'), keywords: ['workflow', 'flow', 'trigger', 'rule'], to: createRoute('/automations') },
  { id: 'new-attribute', label: __('Add new option'), keywords: ['attribute', 'variant', 'option', 'size', 'colour', 'color'], to: createRoute('/attributes') },
  { id: 'new-menu', label: __('Add new menu'), keywords: ['navigation', 'header', 'footer', 'links'], to: createRoute('/storefront/menus') },
  { id: 'new-page', label: __('Add new info page'), keywords: ['about', 'policy', 'terms', 'privacy', 'content'], to: '/storefront/pages/new' },
  { id: 'new-theme', label: __('Add new theme'), keywords: ['design', 'builder', 'template'], to: createRoute('/storefront/theme') },
  { id: 'new-language', label: __('Add new language'), keywords: ['translation', 'locale', 'arabic', 'rtl'], run: () => openSettings('languages') },
  ...(canBuildCustomPlugins
    ? [{ id: 'new-plugin', label: __('Add new plugin'), keywords: ['custom plugin', 'studio', 'app', 'tool'], run: () => openSettings('plugins') }]
    : []),
].map((command) => ({ icon: 'lucide-plus', ...command, keywords: [...CREATE_KEYWORDS, ...command.keywords] }))
