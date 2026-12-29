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
  'commera.order_placed': __('Order placed from abandoned checkout'),
  'commera.checkout_recovered': __('Checkout recovered'),
  'commera.store_order_placed': __('Order placed'),
  'commera.order_paid': __('Order paid'),
  'commera.order_shipped': __('Order shipped'),
  'commera.order_delivered': __('Order delivered'),
  'commera.order_cancelled': __('Order cancelled'),
  'commera.order_refunded': __('Order refunded'),
  'commera.order_returned': __('Order returned'),
  'commera.gift_card_issued': __('Gift card issued'),
  'commera.gift_card_redeemed': __('Gift card redeemed'),
  'commera.gift_card_expired': __('Gift card expired'),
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
  'Commera Gift Card',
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

export const DOCTYPE_LABELS = {
  'Commera Abandoned Checkout': __('Abandoned checkout'),
  'Sales Order': __('Order'),
  Customer: __('Customer'),
  'Product Review': __('Review'),
  'OOS Notify Subscription': __('Back-in-stock alert'),
  'Commera Discount': __('Discount'),
  'Commera Gift Card': __('Gift card'),
  'Commera Cart': __('Cart'),
  'Commera Collection': __('Collection'),
  'Style Attribute Variant': __('Product variant'),
  Quotation: __('Quote'),
  'Delivery Note': __('Delivery note'),
  Shipment: __('Shipment'),
  'Payment Request': __('Payment request'),
  'Sales Invoice': __('Invoice'),
  Item: __('Product'),
}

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
    description: __('Wait up to 60 days after delivery. If no repeat order arrives, send a comeback email.'),
  },
  high_value_order_alert: {
    title: __('High-value order alert'),
    description: __('Get an email alert when a paid store order passes an editable amount threshold.'),
  },
  low_rating_review_alert: {
    title: __('Low-rating review alert'),
    description: __('Get an email alert when a 1- or 2-star review arrives so you can respond fast.'),
  },
  auto_publish_five_star: {
    title: __('Auto-publish 5-star verified reviews'),
    description: __('Publish verified 5-star reviews automatically as soon as shoppers submit them.'),
  },
  b2b_quote_followup: {
    title: __('B2B quote follow-up'),
    description: __('Wait 3 days after you send a wholesale quote, then remind the buyer if they can still pay it.'),
  },
}

const SUBJECT_TRIGGERS = {
  'Doc Created': (subject) => __('{0} created', [subject]),
  'Doc Updated': (subject) => __('{0} updated', [subject]),
  'Doc Deleted': (subject) => __('{0} deleted', [subject]),
  'Doc Submitted': (subject) => __('{0} submitted', [subject]),
  'Doc Cancelled': (subject) => __('{0} cancelled', [subject]),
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

export function doctypeLabel(doctype) {
  return DOCTYPE_LABELS[doctype] ?? doctype ?? ''
}

export function triggerSummary(flow) {
  if (!flow) return ''
  if (flow.trigger_type === 'Custom Event' && flow.custom_event) {
    return EVENT_LABELS[flow.custom_event] ?? flow.custom_event
  }
  if (flow.trigger_type === 'Field Value Changed' && flow.trigger_field) {
    return __('When {0} changes', [String(flow.trigger_field).replaceAll('_', ' ')])
  }
  return TRIGGER_LABELS[flow.trigger_type] ?? flow.trigger_type ?? ''
}

export function triggerHeadline(flow) {
  if (!flow) return ''
  if (flow.trigger_type === 'Custom Event' && flow.custom_event && EVENT_LABELS[flow.custom_event]) {
    return EVENT_LABELS[flow.custom_event]
  }
  const subject = doctypeLabel(flow.document_type)
  const formatSubjectTrigger = SUBJECT_TRIGGERS[flow.trigger_type]
  if (subject && formatSubjectTrigger) {
    return formatSubjectTrigger(subject)
  }
  const parts = []
  if (subject) parts.push(subject)
  const trigger = triggerSummary(flow)
  if (trigger) parts.push(trigger)
  return parts.join(' · ')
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
  const headline = triggerHeadline(flow)
  if (headline) parts.push(headline)
  parts.push(stepCountLabel(flow?.step_count))
  return parts.join(' · ')
}

export function templateCategoryLabel(category) {
  return TEMPLATE_CATEGORY_LABELS[category] ?? category ?? ''
}

export function templateCategoryOptions(templates) {
  if (!Array.isArray(templates) || !templates.length) return TEMPLATE_CATEGORIES
  const present = new Set(templates.map((item) => item.category).filter(Boolean))
  const known = TEMPLATE_CATEGORIES.filter((tab) => tab.value === 'all' || present.has(tab.value))
  const knownValues = new Set(known.map((tab) => tab.value))
  const extras = [...present]
    .filter((value) => !knownValues.has(value))
    .map((value) => ({ value, label: templateCategoryLabel(value) }))
  return [...known, ...extras]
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

const RECORD_ROUTE_NAMES = {
  'Sales Order': 'OrderDetail',
  Quotation: 'QuoteDetail',
  Customer: 'CustomerDetail',
  'Commera Discount': 'DiscountDetail',
  'Commera Gift Card': 'GiftCardDetail',
  'Product Review': 'ReviewDetail',
  'Commera Collection': 'CollectionDetail',
}

export function runRecordRoute(run) {
  const routeName = RECORD_ROUTE_NAMES[run?.reference_doctype]
  if (!routeName || !run?.reference_name) return null
  return { name: routeName, params: { id: run.reference_name } }
}

export function filterTemplates(templates, category) {
  if (!Array.isArray(templates)) return []
  if (!category || category === 'all') return templates
  return templates.filter((item) => item.category === category)
}
