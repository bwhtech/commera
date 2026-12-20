import { __ } from '../data/translation.js'
import { moduleIcon } from './moduleIcons.js'

// The three reports. Home carries a live store's headline numbers, so none of
// them repeats them: each answers a question Home deliberately does not.
export const REPORTS = [
  { label: __('Revenue'), icon: moduleIcon('revenue'), to: '/analytics/revenue', keywords: ['report', 'sales', 'refunds'] },
  { label: __('Inventory report'), icon: moduleIcon('inventory'), to: '/analytics/inventory', keywords: ['report', 'stock', 'dead stock', 'cover'] },
  { label: __('Storefront'), icon: moduleIcon('storefront'), to: '/analytics/storefront', keywords: ['report', 'sessions', 'funnel', 'traffic', 'visitors'] },
]

export const NAV_ITEMS = {
  home: { label: __('Home'), icon: moduleIcon('home'), to: '/', keywords: ['overview', 'dashboard'] },
  orders: { label: __('Orders'), icon: moduleIcon('orders'), to: '/orders', keywords: ['sales', 'fulfil', 'shipments'] },
  quotes: {
    label: __('Quotes'),
    icon: moduleIcon('quotes'),
    to: '/quotes',
    keywords: ['b2b', 'rfq', 'quotation', 'wholesale', 'quote'],
  },
  customers: { label: __('Customers'), icon: moduleIcon('customers'), to: '/customers', keywords: ['people', 'buyers', 'shoppers'] },
  discounts: { label: __('Discounts'), icon: moduleIcon('discounts'), to: '/discounts', keywords: ['coupon', 'code', 'promo', 'offer'] },
  automations: {
    label: __('Automations'),
    icon: moduleIcon('automations'),
    to: '/automations',
    keywords: ['workflow', 'flow', 'automation', 'abandoned checkout', 'trigger', 'rule'],
  },
  // A parent with children is a disclosure, not a destination: /analytics
  // itself holds nothing, so opening it lands on the first report.
  analytics: { label: __('Analytics'), icon: moduleIcon('analytics'), to: '/analytics', children: REPORTS },
  products: { label: __('Products'), icon: moduleIcon('products'), to: '/products', keywords: ['catalogue', 'catalog', 'items'] },
  stock: { label: __('Stock'), icon: moduleIcon('stock'), to: '/inventory', keywords: ['inventory', 'warehouse'] },
  collections: { label: __('Collections'), icon: moduleIcon('collections'), to: '/collections', keywords: ['category', 'categories', 'group'] },
  attributes: { label: __('Options'), icon: moduleIcon('options'), to: '/attributes', keywords: ['attribute', 'variant', 'option', 'size', 'colour', 'color'] },
  theme: { label: __('Themes'), icon: moduleIcon('themes'), to: '/storefront/theme', keywords: ['design', 'brand', 'template', 'look'] },
  navigation: { label: __('Menus'), icon: moduleIcon('menus'), to: '/storefront/menus', keywords: ['menu', 'navigation', 'header', 'footer', 'links'] },
  pages: { label: __('Info Pages'), icon: moduleIcon('pages'), to: '/storefront/pages', keywords: ['about', 'policy', 'returns', 'terms', 'privacy', 'content'] },
  translations: { label: __('Translations'), icon: moduleIcon('translations'), to: '/storefront/translations', keywords: ['translate', 'language', 'arabic', 'localize', 'rtl'] },
  reviews: { label: __('Reviews'), icon: moduleIcon('reviews'), to: '/reviews', keywords: ['ratings', 'feedback', 'testimonials', 'approve'] },
}

export const CORE_SECTIONS = [
  {
    id: 'primary',
    items: [
      NAV_ITEMS.home,
      NAV_ITEMS.orders,
      NAV_ITEMS.quotes,
      NAV_ITEMS.customers,
      NAV_ITEMS.discounts,
      NAV_ITEMS.automations,
      NAV_ITEMS.analytics,
    ],
  },
  { id: 'catalog', label: __('Catalog'), items: [NAV_ITEMS.products, NAV_ITEMS.stock, NAV_ITEMS.collections, NAV_ITEMS.attributes] },
  {
    id: 'storefront',
    label: __('Storefront'),
    items: [NAV_ITEMS.theme, NAV_ITEMS.navigation, NAV_ITEMS.pages, NAV_ITEMS.translations, NAV_ITEMS.reviews],
  },
]
