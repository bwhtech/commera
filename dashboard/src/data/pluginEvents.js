import { ref } from 'vue'
import { dayjs, toast } from 'frappe-ui'
import { useMethodAction } from './api'
import { errorMessage } from './errors'
import { __ } from './translation'
import { bulkSummary, runEach } from '../utils/runEach'

// Worded like the Webhooks tab, for every event in commera/sdk/events.py that a plugin can hear.
const EVENT_LABELS = {
  order_placed: __('Order placed'),
  order_paid: __('Order paid'),
  order_fulfilled: __('Order shipped'),
  order_shipment_dispatched: __('Shipment dispatched'),
  order_delivered: __('Order delivered'),
  order_cancelled: __('Order cancelled'),
  order_refunded: __('Order refunded'),
  order_returned: __('Order returned'),
  order_updated: __('Order updated'),
  product_updated: __('Product updated'),
  inventory_changed: __('Stock changed'),
  collection_updated: __('Collection updated'),
  page_updated: __('Page updated'),
  menu_updated: __('Menu updated'),
  cart_created: __('Cart created'),
  discount_used: __('Discount used'),
  gift_card_issued: __('Gift card issued'),
  gift_card_updated: __('Gift card updated'),
  gift_card_redeemed: __('Gift card redeemed'),
  gift_card_credited: __('Gift card credited'),
  gift_card_debited: __('Gift card debited'),
  gift_card_disabled: __('Gift card disabled'),
  gift_card_expired: __('Gift card expired'),
}

export function eventLabel(event) {
  if (EVENT_LABELS[event]) return EVENT_LABELS[event]
  const words = event.replace(/_/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

export function statusKey(row) {
  if (row.status === 'Done') return 'sent'
  if (row.status === 'Failed') return 'failed'
  if (row.status === 'Running') return 'sending'
  return row.attempts > 0 ? 'retrying' : 'queued'
}

export function failedDeliveriesLabel(count) {
  return count === 1 ? __('1 failed delivery') : __('{0} failed deliveries', [count])
}

export function timeLabel(row) {
  if (row.status !== 'Queued') return dayjs(row.finished_at || row.creation).fromNow()
  // A due retry sits queued until the next worker or scheduler sweep picks it up.
  if (row.next_retry_at && dayjs(row.next_retry_at).isAfter(dayjs())) {
    return __('Next try {0}', [dayjs(row.next_retry_at).fromNow()])
  }
  return __('Waiting to send')
}

// Every delivery is retried even when one is refused, and the list is re-read either way: the
// ones before a refusal were already queued, and stopping there left the screen showing them failed.
export function useDeliveryRetry(onRetried) {
  const retryAction = useMethodAction('commera.events.plugin_events.retry_delivery', { quiet: true })
  const retrying = ref(null)

  async function retry(key, app, deliveries) {
    if (retrying.value) return
    retrying.value = key
    try {
      const result = await runEach(deliveries, (delivery) => retryAction.submit({ delivery }))
      if (!result.failed.length) toast.success(__('Sending to {0} again', [app]))
      else toast.error(bulkSummary(result, retrySentences(app), (error) => errorMessage(error)))
      // The list still shows the old rows until it is read again, so a second click waits for that too.
      await onRetried()
    } finally {
      retrying.value = null
    }
  }

  return { retrying, retry }
}

function retrySentences(app) {
  return {
    all: (count) => (count === 1 ? __('1 delivery queued for {0}', [app]) : __('{0} deliveries queued for {1}', [count, app])),
    some: (done, total, failed) => __('{0} of {1} deliveries queued for {2}. {3} failed', [done, total, app, failed]),
  }
}
