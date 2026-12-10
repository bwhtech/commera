import { __ } from '../data/translation.js'

// The sidebar's destinations. `keywords` are only read by the search palette, which matches a plain
// substring per keyword, so list the words people type.

// The three reports. Home carries a live store's headline numbers, so none of
// them repeats them: each answers a question Home deliberately does not.
export const REPORTS = [
  { label: __('Revenue'), icon: 'lucide-banknote', to: '/analytics/revenue', keywords: ['report', 'sales', 'refunds'] },
  { label: __('Inventory'), icon: 'lucide-boxes', to: '/analytics/inventory', keywords: ['report', 'stock', 'dead stock', 'cover'] },
  { label: __('Storefront'), icon: 'lucide-globe', to: '/analytics/storefront', keywords: ['report', 'sessions', 'funnel', 'traffic', 'visitors'] },
]

export const NAV_ITEMS = {
  home: { label: __('Home'), icon: 'lucide-house', to: '/', keywords: ['overview', 'dashboard'] },
  orders: { label: __('Orders'), icon: 'lucide-shopping-bag', to: '/orders', keywords: ['sales', 'fulfil', 'shipments'] },
  customers: { label: __('Customers'), icon: 'lucide-users', to: '/customers', keywords: ['people', 'buyers', 'shoppers'] },
  discounts: { label: __('Discounts'), icon: 'lucide-badge-percent', to: '/discounts', keywords: ['coupon', 'code', 'promo', 'offer'] },
  // A parent with children is a disclosure, not a destination: /analytics
  // itself holds nothing, so opening it lands on the first report.
  analytics: { label: __('Analytics'), icon: 'lucide-chart-line', to: '/analytics', children: REPORTS },
  products: { label: __('Products'), icon: 'lucide-package', to: '/products', keywords: ['catalogue', 'catalog', 'items'] },
  collections: { label: __('Collections'), icon: 'lucide-layers', to: '/collections', keywords: ['category', 'categories', 'group'] },
  attributes: { label: __('Attributes'), icon: 'lucide-tags', to: '/attributes', keywords: ['variant', 'option', 'size', 'colour', 'color'] },
  theme: { label: __('Themes'), icon: 'lucide-palette', to: '/storefront/theme', keywords: ['design', 'brand', 'template', 'look'] },
  navigation: { label: __('Menus'), icon: 'lucide-list-tree', to: '/storefront/menus', keywords: ['menu', 'navigation', 'header', 'footer', 'links'] },
  pages: { label: __('Info pages'), icon: 'lucide-file-text', to: '/storefront/pages', keywords: ['about', 'policy', 'returns', 'terms', 'privacy', 'content'] },
  translations: { label: __('Translations'), icon: 'lucide-languages', to: '/storefront/translations', keywords: ['translate', 'language', 'arabic', 'localize', 'rtl'] },
  reviews: { label: __('Reviews'), icon: 'lucide-star', to: '/reviews', keywords: ['ratings', 'feedback', 'testimonials', 'approve'] },
}

// The daily work sits ungrouped at the top, the two groups below it are the things you go to on purpose.
// ia/nav.js adds Search and Flow after Home.
export const CORE_SECTIONS = [
  {
    id: 'primary',
    items: [NAV_ITEMS.home, NAV_ITEMS.orders, NAV_ITEMS.customers, NAV_ITEMS.discounts, NAV_ITEMS.analytics],
  },
  { id: 'catalog', label: __('Catalog'), items: [NAV_ITEMS.products, NAV_ITEMS.collections, NAV_ITEMS.attributes] },
  {
    id: 'storefront',
    label: __('Storefront'),
    items: [NAV_ITEMS.theme, NAV_ITEMS.navigation, NAV_ITEMS.pages, NAV_ITEMS.translations, NAV_ITEMS.reviews],
  },
]
