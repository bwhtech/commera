import { __ } from '../../data/translation.js'

export const AUTOMATION_DOCTYPE_QUERY = 'commera.api.admin.automations.search_automation_doctypes'

export const TRIGGER_LABELS = {
  'Doc Created': __('When created'),
  'Doc Updated': __('When updated'),
  'Field Value Changed': __('When a field changes'),
  'Doc Deleted': __('When deleted'),
  'Doc Submitted': __('When submitted'),
  'Doc Cancelled': __('When cancelled'),
  'Date Based': __('On a date'),
  Scheduled: __('On a schedule'),
  'Custom Event': __('On event'),
  Manual: __('Manual'),
}

export const EVENT_LABELS = {
  'commera.checkout_abandoned': __('Checkout abandoned'),
  'commera.order_placed': __('Order placed'),
  'commera.checkout_recovered': __('Checkout recovered'),
}

export const TRIGGER_FILTER_OPTIONS = [
  'Custom Event',
  'Doc Created',
  'Doc Updated',
  'Field Value Changed',
  'Doc Submitted',
  'Doc Cancelled',
  'Date Based',
  'Scheduled',
  'Manual',
]

export const DOCTYPE_FILTER_OPTIONS = [
  'Commera Abandoned Checkout',
  'Sales Order',
  'Customer',
  'Product Review',
  'OOS Notify Subscription',
  'Commera Discount',
  'Commera Cart',
  'Commera Collection',
  'Style Attribute Variant',
  'Quotation',
  'Delivery Note',
  'Shipment',
  'Payment Request',
  'Sales Invoice',
  'Item',
]

const RUN_STATUS_LABELS = {
  Success: __('Succeeded'),
  Running: __('Running'),
  Waiting: __('Waiting'),
  Failed: __('Failed'),
  'Partially Failed': __('Partly failed'),
  Skipped: __('Skipped'),
}

const RUN_STATUS_THEMES = {
  Success: 'green',
  Running: 'blue',
  Waiting: 'amber',
  Failed: 'red',
  'Partially Failed': 'red',
  Skipped: 'gray',
}

export function triggerSummary(flow) {
  if (!flow) return ''
  if (flow.trigger_type === 'Custom Event' && flow.custom_event) {
    return EVENT_LABELS[flow.custom_event] ?? flow.custom_event
  }
  if (flow.trigger_type === 'Field Value Changed' && flow.trigger_field) {
    return __('When {0} changes', [flow.trigger_field])
  }
  return TRIGGER_LABELS[flow.trigger_type] ?? flow.trigger_type ?? ''
}

export function stepCountLabel(count) {
  const total = Number(count || 0)
  if (total === 1) return __('1 step')
  return __('{0} steps', [total])
}

export function runCountLabel(count) {
  const total = Number(count || 0)
  if (total === 0) return __('Never run')
  if (total === 1) return __('1 run')
  return __('{0} runs', [total])
}

export function runStatusLabel(status) {
  return RUN_STATUS_LABELS[status] ?? status ?? ''
}

export function runStatusTheme(status) {
  return RUN_STATUS_THEMES[status] ?? 'gray'
}

export function automationMetaLine(flow) {
  const parts = []
  if (flow?.document_type) parts.push(flow.document_type)
  const trigger = triggerSummary(flow)
  if (trigger) parts.push(trigger)
  parts.push(stepCountLabel(flow?.step_count))
  return parts.join(' · ')
}
