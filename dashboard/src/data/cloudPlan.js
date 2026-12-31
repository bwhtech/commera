// The pure half of data/commeraCloud.js, kept apart so `node --test` can import it.
import { count } from './format.js'
import { __ } from './translation.js'

export const SUPPORT_EMAIL = 'team@bwh.tech'

const UNLIMITED = -1
const NEAR_LIMIT_PERCENT = 80

const SERVICES = {
  push: {
    label: __('Push notifications'),
    description: __('New orders and low stock, sent to the Commera app on your phone.'),
    icon: 'lucide-bell',
  },
  // Commera cannot send WhatsApp messages yet, so its limit shows only in the comparison.
  whatsapp_shared: {
    label: __('WhatsApp (our number)'),
    icon: 'lucide-message-circle',
    comingSoon: true,
  },
  whatsapp_own: {
    label: __('WhatsApp (your number)'),
    icon: 'lucide-message-circle',
    comingSoon: true,
  },
}

// What the page shows a store before it connects. Drop `comingSoon` once Commera can send the messages.
export const FEATURES = [
  {
    key: 'push',
    label: __('Push notifications'),
    description: __('New orders and low stock, on your phone.'),
  },
  {
    key: 'whatsapp_messages',
    label: __('WhatsApp messages'),
    description: __('Order updates to your customers.'),
    comingSoon: true,
  },
  {
    key: 'sms',
    label: __('SMS codes'),
    description: __('Customer sign-in by mobile number.'),
    comingSoon: true,
  },
]

// The offer under the features: what the store gets, and what this person can do about it.
export function describeWelcome({ on_frappe_cloud: isOnFrappeCloud, can_manage: canManage, linked_site: linkedSite, hostname }) {
  if (isOnFrappeCloud) {
    return {
      title: __('Your store connects on its own'),
      description: canManage
        ? __('Frappe Cloud stores usually connect within an hour.')
        : __('Frappe Cloud stores usually connect within an hour. A System Manager can also connect it now.'),
      action: __('Connect now'),
      icon: 'lucide-link',
    }
  }
  // A linked site that is not connected answers to a new address since it linked.
  if (linkedSite) {
    const addresses = [isolate(linkedSite), isolate(hostname)]
    return {
      hasMoved: true,
      title: __('Your store has a new address'),
      description: canManage
        ? __('It moved from {0} to {1}. Connect it again to get push notifications.', addresses)
        : __('It moved from {0} to {1}. Ask a System Manager to connect it again.', addresses),
      action: __('Connect again'),
    }
  }
  if (!canManage) {
    return {
      title: __('Ask a System Manager to connect this store'),
      description: __('It starts on the Free plan. We review each new business before push notifications start.'),
    }
  }
  return {
    title: __('Start on the Free plan'),
    description: __('We review each new business before push notifications start.'),
    action: __('Continue with email'),
  }
}

export function describeService({ service, monthly_limit: limit, used = 0 }) {
  const isUnlimited = limit === UNLIMITED
  const percent = isUnlimited || !limit ? 0 : Math.min((used / limit) * 100, 100)
  return {
    ...SERVICES[service],
    key: service,
    limit: limitText(limit),
    allowance: isUnlimited ? __('Unlimited') : __('{0} a month', [count(limit)]),
    usage: isUnlimited ? __('{0} used', [count(used)]) : __('{0} of {1} used', [count(used), count(limit)]),
    percent,
    isNearLimit: percent >= NEAR_LIMIT_PERCENT,
    isAtLimit: percent === 100,
  }
}

const limitText = (limit) => (limit === UNLIMITED ? __('Unlimited') : count(limit))

// One row for each service, with one limit for each plan: null where a plan does not include it.
export function comparePlans(plans) {
  const services = [...new Set(plans.flatMap((plan) => plan.services.map((row) => row.service)))]
  return services.map((service) => ({
    key: service,
    label: SERVICES[service].label,
    limits: plans.map((plan) => {
      const row = plan.services.find((candidate) => candidate.service === service)
      return row ? limitText(row.monthly_limit) : null
    }),
  }))
}

const ACCESS_PROBLEMS = {
  refused: () => ({
    title: __('This store is no longer connected'),
    description: __('Connect it again to use Commera Cloud.'),
    canReconnect: true,
  }),
  team_rejected: (business) => ({
    title: __('{0} was not approved', [business]),
    description: __('You can connect again with another business.'),
    canReconnect: true,
    hasSupport: true,
  }),
  team_suspended: (business) => ({
    title: __('{0} is suspended', [business]),
    description: __('Order alerts are off for this store.'),
    hasSupport: true,
  }),
  site_disabled: () => ({
    title: __('This store is turned off'),
    description: __('Order alerts are off for this store.'),
    hasSupport: true,
  }),
}

// Keeps a name or an address in its own direction inside an Arabic sentence.
export const isolate = (text) => `\u2068${text}\u2069`

export const accessProblem = (access, business = '') => ACCESS_PROBLEMS[access]?.(isolate(business)) ?? null
