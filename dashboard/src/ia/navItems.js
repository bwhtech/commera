import { BUILT_IN_REPORTS } from '../data/analytics.js'
import { hasInsights } from '../data/boot.js'
import { __ } from '../data/translation.js'
import { moduleIcon } from './moduleIcons.js'

// Each report is an Insights dashboard (data/analytics.js) that answers one question:
// what sells, who visits, what to restock, and who comes back.
export const REPORTS = [
  { label: __('Sales'), icon: moduleIcon('revenue'), to: '/analytics/sales', keywords: ['report', 'revenue', 'orders', 'discounts'] },
  { label: __('Inventory report'), icon: moduleIcon('inventory'), to: '/analytics/inventory', keywords: ['report', 'stock', 'dead stock', 'cover'] },
  { label: __('Storefront'), icon: moduleIcon('storefront'), to: '/analytics/storefront', keywords: ['report', 'sessions', 'funnel', 'traffic', 'visitors'] },
  { label: __('Customer report'), icon: moduleIcon('returning'), to: '/analytics/customers', keywords: ['report', 'returning', 'repeat', 'win back'] },
]

// A store without Insights sees only the reports Commera draws itself.
export function getAvailableReports(insightsInstalled) {
  return insightsInstalled ? REPORTS : REPORTS.filter(({ to }) => BUILT_IN_REPORTS.includes(to.split('/').pop()))
}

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
  giftCards: {
    label: __('Gift cards'),
    icon: moduleIcon('gift-cards'),
    to: '/gift-cards',
    keywords: ['gift card', 'gift cards', 'voucher', 'store credit', 'balance'],
  },
  automations: {
    label: __('Automations'),
    icon: moduleIcon('automations'),
    to: '/automations',
    keywords: ['workflow', 'flow', 'automation', 'abandoned checkout', 'trigger', 'rule'],
  },
  // A parent with children is a disclosure, not a destination: /analytics
  // itself holds nothing, so opening it lands on the first report.
  analytics: { label: __('Analytics'), icon: moduleIcon('analytics'), to: '/analytics', children: getAvailableReports(hasInsights) },
  products: { label: __('Products'), icon: moduleIcon('products'), to: '/products', keywords: ['catalogue', 'catalog', 'items'] },
  stock: { label: __('Stock'), icon: moduleIcon('stock'), to: '/inventory', keywords: ['inventory', 'warehouse', 'add stock', 'receive', 'inward', 'grn'] },
  collections: { label: __('Collections'), icon: moduleIcon('collections'), to: '/collections', keywords: ['category', 'categories', 'group'] },
  attributes: { label: __('Options'), icon: moduleIcon('options'), to: '/attributes', keywords: ['attribute', 'variant', 'option', 'size', 'colour', 'color'] },
  theme: { label: __('Themes'), icon: moduleIcon('themes'), to: '/storefront/theme', keywords: ['design', 'brand', 'template', 'look'] },
  navigation: { label: __('Menus'), icon: moduleIcon('menus'), to: '/storefront/menus', keywords: ['menu', 'navigation', 'header', 'footer', 'links'] },
  pages: { label: __('Info pages'), icon: moduleIcon('pages'), to: '/storefront/pages', keywords: ['about', 'policy', 'returns', 'terms', 'privacy', 'content'] },
  translations: { label: __('Translations'), icon: moduleIcon('translations'), to: '/storefront/translations', keywords: ['translate', 'language', 'arabic', 'localize', 'rtl'] },
  reviews: { label: __('Reviews'), icon: moduleIcon('reviews'), to: '/reviews', keywords: ['ratings', 'feedback', 'testimonials', 'approve'] },
}

export const CORE_SECTIONS = [
  { id: 'primary', items: [NAV_ITEMS.home, NAV_ITEMS.analytics] },
  { id: 'catalog', label: __('Catalog'), items: [NAV_ITEMS.products, NAV_ITEMS.stock, NAV_ITEMS.collections, NAV_ITEMS.attributes] },
  { id: 'selling', label: __('Selling'), items: [NAV_ITEMS.orders, NAV_ITEMS.quotes, NAV_ITEMS.customers] },
  {
    id: 'marketing',
    label: __('Marketing'),
    items: [NAV_ITEMS.discounts, NAV_ITEMS.giftCards, NAV_ITEMS.automations, NAV_ITEMS.reviews],
  },
  {
    id: 'storefront',
    label: __('Storefront'),
    items: [NAV_ITEMS.theme, NAV_ITEMS.navigation, NAV_ITEMS.pages, NAV_ITEMS.translations],
  },
]
