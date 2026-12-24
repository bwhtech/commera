import { registerAutomationStyles } from '@framework/ui/AutomationBuilder'

let registered = false

export function registerCommeraAutomationStyles() {
  if (registered) return
  registered = true
  registerAutomationStyles({
    actions: {
      SendAbandonedCheckoutEmail: { icon: 'lucide-mail', tone: 'blue' },
      SendStoreEmail: { icon: 'lucide-mail', tone: 'blue' },
      SendStoreEmailTemplate: { icon: 'lucide-mail', tone: 'blue' },
      SendQuoteReminder: { icon: 'lucide-mail', tone: 'blue' },
      GenerateDiscountCode: { icon: 'lucide-ticket-percent', tone: 'green' },
      IssueGiftCard: { icon: 'lucide-gift', tone: 'green' },
      SetCustomerGroup: { icon: 'lucide-users', tone: 'blue' },
    },
    events: {
      'commera.checkout_abandoned': { icon: 'lucide-shopping-cart', tone: 'amber' },
      'commera.order_placed': { icon: 'lucide-shopping-bag', tone: 'green' },
      'commera.checkout_recovered': { icon: 'lucide-circle-check', tone: 'green' },
      'commera.store_order_placed': { icon: 'lucide-shopping-bag', tone: 'blue' },
      'commera.order_paid': { icon: 'lucide-credit-card', tone: 'green' },
      'commera.order_shipped': { icon: 'lucide-truck', tone: 'cyan' },
      'commera.order_delivered': { icon: 'lucide-package-check', tone: 'green' },
      'commera.order_cancelled': { icon: 'lucide-circle-x', tone: 'red' },
      'commera.order_refunded': { icon: 'lucide-rotate-ccw', tone: 'orange' },
      'commera.order_returned': { icon: 'lucide-package-x', tone: 'amber' },
      'commera.gift_card_issued': { icon: 'lucide-gift', tone: 'green' },
      'commera.gift_card_redeemed': { icon: 'lucide-credit-card', tone: 'blue' },
      'commera.gift_card_expired': { icon: 'lucide-clock', tone: 'amber' },
    },
  })
}
