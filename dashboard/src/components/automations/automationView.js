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
  'commera.store_order_placed': __('Store order placed'),
  'commera.order_paid': __('Order paid'),
  'commera.order_shipped': __('Order shipped'),
  'commera.order_delivered': __('Order delivered'),
  'commera.order_cancelled': __('Order cancelled'),
  'commera.order_refunded': __('Order refunded'),
  'commera.order_returned': __('Order returned'),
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

export const TEMPLATE_CATEGORIES = [
  { value: 'all', label: __('All') },
  { value: 'Retention', label: __('Retention') },
  { value: 'Operations', label: __('Operations') },
  { value: 'Reviews', label: __('Reviews') },
  { value: 'Wholesale', label: __('Wholesale') },
]

const TEMPLATE_CATEGORY_LABELS = Object.fromEntries(
  TEMPLATE_CATEGORIES.map((item) => [item.value, item.label]),
)

const TEMPLATE_ICONS = {
  post_delivery_review: 'lucide-star',
  win_back_60d: 'lucide-heart-handshake',
  high_value_order_alert: 'lucide-bell-ring',
  low_rating_review_alert: 'lucide-message-square-warning',
  auto_publish_five_star: 'lucide-badge-check',
  b2b_quote_followup: 'lucide-file-text',
}

const TEMPLATE_COPY = {
  post_delivery_review: {
    title: __('Post-delivery review request'),
    description: __('Wait 5 days after delivery, then send a branded email inviting a product review.'),
  },
  win_back_60d: {
    title: __('60-day customer win-back'),
    description: __('Wait up to 60 days after delivery for a repeat order; if none arrives, send a comeback email.'),
  },
  high_value_order_alert: {
    title: __('High-value order alert'),
    description: __('Notify your team immediately when a paid storefront order exceeds your threshold.'),
  },
  low_rating_review_alert: {
    title: __('Low-rating review alert'),
    description: __('Email your team whenever a 1- or 2-star product review is submitted so you can respond fast.'),
  },
  auto_publish_five_star: {
    title: __('Auto-publish 5-star verified reviews'),
    description: __('Automatically publish verified-purchase 5-star reviews as soon as shoppers submit them.'),
  },
  b2b_quote_followup: {
    title: __('B2B quote follow-up'),
    description: __('Wait 3 days after submitting a quote, then follow up with the buyer if it is still open.'),
  },
}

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

export function templateCategoryLabel(category) {
  return TEMPLATE_CATEGORY_LABELS[category] ?? category ?? ''
}

export function templateTitle(template) {
  return TEMPLATE_COPY[template?.id]?.title ?? template?.title ?? ''
}

export function templateDescription(template) {
  return TEMPLATE_COPY[template?.id]?.description ?? template?.description ?? ''
}

export function templateIcon(template) {
  return TEMPLATE_ICONS[template?.id] ?? 'lucide-workflow'
}

export function filterTemplates(templates, category) {
  if (!Array.isArray(templates)) return []
  if (!category || category === 'all') return templates
  return templates.filter((item) => item.category === category)
}
