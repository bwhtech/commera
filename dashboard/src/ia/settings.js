import { watch } from 'vue'
import { settings as settingsState } from './settingsRoute'
import { canBuildCustomPlugins, isAdmin, isMcpSettingsAvailable } from '../data/boot'
import { isCloudBillingAvailable } from '../data/cloudBilling'
import { isCloudDomainsAvailable } from '../data/cloudDomains'
import { __ } from '../data/translation'
import { pluginSettingsTabs } from './plugins'

export { openSettings, settings } from './settingsRoute'

// Hidden panels stay mounted; reset drill-in state on close so it cannot leak into the next visit.
export function onSettingsClose(reset) {
  watch(
    () => settingsState.open,
    (isOpen) => {
      if (!isOpen) reset()
    },
  )
}

const ALL_TABS = [
  {
    value: 'profile',
    group: 'account',
    label: __('Profile'),
    icon: 'lucide-circle-user-round',
    keywords: ['profile', 'account', 'my name', 'photo', 'avatar', 'password', 'change password'],
  },
  {
    value: 'general',
    group: 'store',
    label: __('General'),
    icon: 'lucide-store',
    keywords: ['store', 'shop', 'name', 'address', 'currency', 'timezone', 'contact', 'company'],
  },
  ...(isCloudDomainsAvailable
    ? [
        {
          value: 'domains',
          group: 'store',
          label: __('Domains'),
          icon: 'lucide-link-2',
          keywords: ['domain', 'custom domain', 'dns', 'ssl', 'certificate', 'url', 'address', 'frappe cloud'],
        },
      ]
    : []),
  {
    value: 'markets',
    group: 'store',
    label: __('Markets'),
    icon: 'lucide-globe',
    keywords: ['market', 'markets', 'country', 'countries', 'currency', 'price list', 'region', 'international', 'tax'],
  },
  {
    value: 'languages',
    group: 'store',
    label: __('Languages'),
    icon: 'lucide-languages',
    keywords: ['language', 'languages', 'locale', 'default language', 'publish', 'right to left', 'rtl', 'arabic'],
  },
  {
    value: 'emails',
    group: 'store',
    label: __('Emails'),
    icon: 'lucide-mail',
    keywords: ['email', 'emails', 'notification', 'template', 'order confirmation', 'cancellation', 'back in stock', 'sign-in code', 'test email', 'abandoned checkout', 'recovery'],
  },
  {
    value: 'users',
    group: 'store',
    label: __('Users'),
    icon: 'lucide-users',
    keywords: ['user', 'users', 'team', 'staff', 'member', 'invite', 'invitation', 'access'],
  },
  {
    value: 'payments',
    group: 'selling',
    label: __('Payments'),
    icon: 'lucide-credit-card',
    keywords: ['stripe', 'razorpay', 'mpesa', 'm-pesa', 'safaricom', 'daraja', 'stk push', 'mobile money', 'upi', 'card', 'keys', 'gateway', 'checkout', 'cash on delivery', 'cod', 'refund'],
  },
  {
    value: 'shipping',
    group: 'selling',
    label: __('Shipping'),
    icon: 'lucide-truck',
    keywords: ['carrier', 'shiprocket', 'aftership', 'rates', 'courier', 'delivery', 'tracking', 'free shipping'],
  },
  {
    value: 'pickup',
    group: 'selling',
    label: __('Pickup locations'),
    icon: 'lucide-map-pin',
    keywords: ['pickup', 'warehouse', 'collect', 'store pickup', 'branch', 'address'],
  },
  {
    value: 'checkout',
    group: 'selling',
    label: __('Checkout', null, 'Storefront checkout'),
    icon: 'lucide-shopping-cart',
    keywords: ['checkout', 'guest', 'guest checkout', 'order link', 'track order', 'without account', 'abandoned checkout', 'recovery email', 'return', 'returns', 'return window', 'return period'],
  },
  {
    value: 'taxes',
    group: 'selling',
    label: __('Taxes'),
    icon: 'lucide-percent',
    keywords: ['tax', 'taxes', 'gst', 'vat', 'gstin', 'hsn', 'sac', 'invoice', 'inclusive', 'exclusive', 'india compliance'],
  },
  {
    value: 'wholesale',
    group: 'selling',
    label: __('Wholesale'),
    icon: 'lucide-building-2',
    keywords: ['b2b', 'wholesale', 'business', 'trade', 'po number', 'purchase order', 'price list', 'approval'],
  },
  {
    value: 'gift-cards',
    group: 'selling',
    label: __('Gift cards'),
    icon: 'lucide-gift',
    keywords: ['gift card', 'gift cards', 'voucher', 'liability', 'expiry', 'expiration', 'balance checker', 'breakage', 'store credit'],
  },
  {
    value: 'commera-cloud',
    group: 'connections',
    label: 'Commera Cloud',
    icon: 'lucide-cloud',
    keywords: ['commera cloud', 'cloud', 'services', 'plan', 'limits', 'usage', 'push notifications', 'whatsapp', 'amazon', 'seller central', 'marketplace'],
  },
  {
    value: 'analytics',
    group: 'connections',
    label: __('Analytics & pixels'),
    icon: 'lucide-chart-line',
    keywords: ['ga4', 'google analytics', 'pixel', 'tracking', 'meta', 'apps', 'integrations'],
  },
  {
    value: 'plugins',
    group: 'connections',
    label: __('Plugins'),
    icon: 'lucide-blocks',
    keywords: ['plugins', 'apps', 'installed', 'deliveries', 'failed', 'retry', ...(canBuildCustomPlugins ? ['custom plugin', 'studio'] : [])],
  },
  {
    value: 'webhooks',
    group: 'connections',
    label: __('Webhooks'),
    icon: 'lucide-webhook',
    keywords: ['webhooks', 'headless', 'storefront', 'events', 'endpoint', 'signing secret', 'hmac', 'integration'],
  },
  // Built-in MCP shipped with Frappe v16 and lives on System Settings (System Manager only).
  ...(isMcpSettingsAvailable
    ? [
        {
          value: 'ai-agents',
          group: 'connections',
          label: __('AI agents'),
          icon: 'lucide-bot',
          keywords: ['ai', 'agents', 'mcp', 'claude', 'chatgpt', 'model context protocol', 'instructions', 'server'],
        },
      ]
    : []),
  ...pluginSettingsTabs().map((tab) => ({ ...tab, group: 'installed-plugins' })),
  // Only on a Frappe Cloud v2 site for System Managers; elsewhere /settings/billing falls back to General.
  ...(isCloudBillingAvailable
    ? [
        {
          value: 'billing',
          group: 'system',
          label: __('Plan & billing'),
          icon: 'lucide-receipt',
          keywords: ['billing', 'plan', 'subscription', 'invoice', 'payment method', 'trial', 'frappe cloud'],
        },
      ]
    : []),
  {
    value: 'advanced',
    group: 'system',
    label: __('Advanced'),
    icon: 'lucide-sliders-horizontal',
    keywords: ['developer', 'api', 'reset', 'danger', 'cache', 'debug'],
  },
  {
    value: 'about',
    group: 'system',
    label: __('About'),
    icon: 'lucide-info',
    keywords: ['about', 'version', 'changelog', 'release', 'documentation', 'help', 'issue', 'bug', 'erpnext', 'frappe'],
  },
]

// Single source of truth for AppSettingsDialog sidebar nav, router validation, and SearchPalette.
const LIMITED_TABS = canBuildCustomPlugins ? ['profile', 'plugins'] : ['profile']
export const SETTINGS_TABS = isAdmin ? ALL_TABS : ALL_TABS.filter((tab) => LIMITED_TABS.includes(tab.value))

export const SETTINGS_NAV_GROUPS = [
  { id: 'account', label: __('Account') },
  { id: 'store', label: __('Store') },
  { id: 'selling', label: __('Selling') },
  { id: 'connections', label: __('Connections') },
  { id: 'installed-plugins', label: __('App plugins') },
  { id: 'system', divider: true },
]
  .map((group) => ({ ...group, tabs: SETTINGS_TABS.filter((tab) => tab.group === group.id) }))
  .filter((group) => group.tabs.length)
