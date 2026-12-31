// The pure half of data/commeraCloud.js, kept apart so `node --test` can import it.
import { count } from './format.js'
import { __ } from './translation.js'

const UNLIMITED = -1
const NEAR_LIMIT_PERCENT = 80

const SERVICES = {
  push: {
    label: __('Push notifications'),
    description: __('New orders and low stock, sent to the Commera app on your phone.'),
    icon: 'lucide-bell',
  },
  // Commera cannot send WhatsApp messages yet, so its limit shows with no usage.
  whatsapp_shared: {
    label: __('WhatsApp from the Commera number'),
    icon: 'lucide-message-circle',
    comingSoon: true,
  },
  whatsapp_own: {
    label: __('WhatsApp from your own number'),
    icon: 'lucide-message-circle',
    comingSoon: true,
  },
}

export function describeService({ service, monthly_limit: limit, used = 0 }) {
  const isUnlimited = limit === UNLIMITED
  const percent = isUnlimited || !limit ? 0 : Math.min((used / limit) * 100, 100)
  return {
    ...SERVICES[service],
    key: service,
    allowance: isUnlimited ? __('Unlimited') : __('{0} a month', [count(limit)]),
    usage: isUnlimited ? __('{0} used', [count(used)]) : __('{0} of {1} used', [count(used), count(limit)]),
    percent,
    isNearLimit: percent >= NEAR_LIMIT_PERCENT,
  }
}

const ACCESS_PROBLEMS = {
  refused: {
    title: __('This store is no longer connected'),
    description: __('Commera Cloud stopped accepting this store. Connect it again to use its services.'),
    canReconnect: true,
  },
  team_rejected: {
    title: __('Your team was not approved'),
    description: __('Contact support, or connect again with another team.'),
    canReconnect: true,
  },
  team_suspended: {
    title: __('Your team is suspended'),
    description: __('Commera Cloud services are off for this store. Contact support to turn them on.'),
  },
  site_disabled: {
    title: __('This store is turned off'),
    description: __('Commera Cloud services are off for this store. Contact support to turn them on.'),
  },
}

export const accessProblem = (access) => ACCESS_PROBLEMS[access] ?? null
