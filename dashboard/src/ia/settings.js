import { watch } from 'vue'
import { settings as settingsState } from './settingsRoute'
import { isMcpSettingsAvailable } from '../data/boot'
import { isCloudBillingAvailable } from '../data/cloudBilling'
import { isCloudDomainsAvailable } from '../data/cloudDomains'
import { __ } from '../data/translation'
import { ShippingIcon } from './moduleIcons'
import { pluginSettingsTabs } from './plugins'

// Derived from the URL in ia/settingsRoute; re-exported because this is still the door the
// rest of the app knocks on.
export { openSettings, settings } from './settingsRoute'

// Hidden panels stay mounted. Reset drill-in state on close so it cannot leak into the next visit.
export function onSettingsClose(reset) {
  watch(
    () => settingsState.open,
    (isOpen) => {
      if (!isOpen) reset()
    },
  )
}

// `value` must stay identical to AppSettingsDialog's SettingsNavItem values. The palette
// matches a plain substring per keyword — no tokenising — so list the words people type.
export const SETTINGS_TABS = [
  {
    value: 'general',
    label: __('General'),
    icon: 'lucide-store',
    keywords: ['store', 'shop', 'name', 'address', 'currency', 'timezone', 'contact', 'company'],
  },
  {
    value: 'appearance',
    label: __('Appearance'),
    icon: 'lucide-sun-moon',
    keywords: ['theme', 'dark', 'light', 'colour', 'color', 'logo', 'brand'],
  },
  {
    value: 'emails',
    label: __('Emails'),
    icon: 'lucide-mail',
    keywords: ['email', 'emails', 'notification', 'template', 'order confirmation', 'cancellation', 'back in stock', 'sign-in code', 'test email'],
  },
  {
    value: 'languages',
    label: __('Languages'),
    icon: 'lucide-languages',
    keywords: ['language', 'languages', 'locale', 'default language', 'publish', 'right to left', 'rtl', 'arabic'],
  },
  {
    value: 'markets',
    label: __('Markets'),
    icon: 'lucide-globe',
    keywords: ['market', 'markets', 'country', 'countries', 'currency', 'price list', 'region', 'international', 'tax'],
  },
  {
    value: 'taxes',
    label: __('Taxes'),
    icon: 'lucide-percent',
    keywords: ['tax', 'taxes', 'gst', 'vat', 'gstin', 'hsn', 'sac', 'invoice', 'inclusive', 'exclusive', 'india compliance'],
  },
  {
    value: 'payments',
    label: __('Payments'),
    icon: 'lucide-credit-card',
    keywords: ['stripe', 'razorpay', 'mpesa', 'm-pesa', 'safaricom', 'daraja', 'stk push', 'mobile money', 'upi', 'card', 'keys', 'gateway', 'checkout', 'cash on delivery', 'cod', 'refund'],
  },
  {
    value: 'shipping',
    label: __('Shipping'),
    icon: ShippingIcon,
    keywords: ['carrier', 'shiprocket', 'aftership', 'rates', 'courier', 'delivery', 'tracking', 'free shipping'],
  },
  {
    value: 'locations',
    label: __('Pickup locations'),
    icon: 'lucide-map-pin',
    keywords: ['pickup', 'warehouse', 'collect', 'store pickup', 'branch', 'address'],
  },
  {
    value: 'checkout',
    label: __('Checkout', null, 'Storefront checkout'),
    icon: 'lucide-shopping-cart',
    keywords: ['checkout', 'guest', 'guest checkout', 'order link', 'track order', 'without account'],
  },
  {
    value: 'b2b',
    label: __('Wholesale'),
    icon: 'lucide-building-2',
    keywords: ['b2b', 'wholesale', 'business', 'trade', 'po number', 'purchase order', 'price list', 'approval'],
  },
  {
    value: 'apps',
    label: __('Analytics'),
    icon: 'lucide-chart-line',
    keywords: ['ga4', 'google analytics', 'pixel', 'tracking', 'meta', 'apps', 'integrations'],
  },
  {
    value: 'plugins',
    label: __('Plugins'),
    icon: 'lucide-blocks',
    keywords: ['plugins', 'apps', 'installed', 'deliveries', 'failed', 'retry'],
  },
  {
    value: 'webhooks',
    label: __('Webhooks'),
    icon: 'lucide-webhook',
    keywords: ['webhooks', 'headless', 'storefront', 'events', 'endpoint', 'signing secret', 'hmac', 'integration'],
  },
  {
    value: 'advanced',
    label: __('Advanced'),
    icon: 'lucide-sliders-horizontal',
    keywords: ['developer', 'api', 'reset', 'danger', 'cache', 'debug'],
  },
  // Built-in MCP shipped with Frappe v16 and lives on System Settings (System Manager only).
  ...(isMcpSettingsAvailable
    ? [
        {
          value: 'mcp',
          label: __('MCP'),
          icon: 'lucide-bot',
          keywords: ['ai', 'agents', 'mcp', 'claude', 'chatgpt', 'model context protocol', 'instructions', 'server'],
        },
      ]
    : []),
  // Only on a Frappe Cloud v2 site, for a System Manager: elsewhere /settings/billing falls
  // back to General and the palette never offers it.
  ...(isCloudBillingAvailable
    ? [
        {
          value: 'billing',
          label: __('Billing'),
          icon: 'lucide-receipt',
          keywords: ['billing', 'plan', 'subscription', 'invoice', 'payment method', 'trial', 'frappe cloud'],
        },
      ]
    : []),
  ...(isCloudDomainsAvailable
    ? [
        {
          value: 'domains',
          label: __('Domains'),
          icon: 'lucide-globe',
          keywords: ['domain', 'custom domain', 'dns', 'ssl', 'certificate', 'url', 'address', 'frappe cloud'],
        },
      ]
    : []),
  // Each installed plugin's own tab, appended so the search palette finds them as well.
  ...pluginSettingsTabs(),
]
