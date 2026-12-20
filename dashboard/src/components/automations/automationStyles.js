import { registerAutomationStyles } from '@framework/ui/AutomationBuilder'

let registered = false

export function registerCommeraAutomationStyles() {
  if (registered) return
  registered = true
  registerAutomationStyles({
    actions: {
      SendAbandonedCheckoutEmail: { icon: 'lucide-mail', tone: 'amber' },
    },
    events: {
      'commera.checkout_abandoned': { icon: 'lucide-shopping-cart', tone: 'amber' },
      'commera.order_placed': { icon: 'lucide-shopping-bag', tone: 'green' },
      'commera.checkout_recovered': { icon: 'lucide-circle-check', tone: 'green' },
    },
  })
}
