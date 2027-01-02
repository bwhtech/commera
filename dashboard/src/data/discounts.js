import { ref, toValue, watch } from 'vue'
import { refDebounced } from '@vueuse/core'
import { createAdminCaller } from './adminCaller'
import { methodUrl, useAdminRead } from './api'
import { bootValue, language } from './boot'
import { count, dateRange, moneyIn, shortDate } from './format'
import { __ } from './translation'

export const DISCOUNT_TYPES = [
  {
    slug: 'products',
    value: 'Amount Off Products',
    label: __('Amount off products'),
    icon: 'lucide-tag',
    description: __('Take a percentage or an amount off some or all products.'),
  },
  {
    slug: 'order',
    value: 'Amount Off Order',
    label: __('Amount off order'),
    icon: 'lucide-shopping-cart',
    description: __('Take a percentage or an amount off the whole order.'),
  },
  {
    slug: 'buy-x-get-y',
    value: 'Buy X Get Y',
    label: __('Buy X get Y'),
    icon: 'lucide-gift',
    description: __('Such as buy 2 shirts, get 1 free.'),
  },
  {
    slug: 'shipping',
    value: 'Free Shipping',
    label: __('Free shipping'),
    icon: 'lucide-truck',
    description: __('Make delivery free, or charge less for it.'),
  },
]

export const discountTypeByValue = Object.fromEntries(DISCOUNT_TYPES.map((type) => [type.value, type]))
export const discountTypeBySlug = Object.fromEntries(DISCOUNT_TYPES.map((type) => [type.slug, type]))

export const discountTypeLabel = (discount) =>
  discountTypeByValue[discount.discount_type]?.label ?? discount.discount_type

// A free shipping offer names its own type, or says it is only part of the price.
export const typeLine = (discount) => (discount.discount_type === 'Free Shipping' ? null : discountTypeLabel(discount))

export const statusKey = (status) => status.toLowerCase().replaceAll(' ', '_')

export function discountHeading(discount) {
  if (discount.method === 'Automatic') return discount.title || __('Untitled discount')
  if (discount.code) return discount.code
  return discount.generated_codes
    ? discount.generated_codes === 1
      ? __('1 unique code')
      : __('{0} unique codes', [discount.generated_codes])
    : discount.title || __('No code yet')
}

export const SCOPE_TARGETS = {
  'Specific Products': { targetType: 'Item', label: __('Products'), placeholder: __('Search products') },
  'Specific Collections': { targetType: 'Item Group', label: __('Collections'), placeholder: __('Search collections') },
  'Specific Brands': { targetType: 'Brand', label: __('Brands'), placeholder: __('Search brands') },
}

export function scopedTargets(discount) {
  const targetType = SCOPE_TARGETS[discount.applies_to]?.targetType
  return discount.targets.filter((row) => row.role !== 'Applies To' || row.target_type === targetType)
}

// Dates start and end on the store's day, not the browser's or UTC's.
export function storeToday(now = new Date()) {
  const timeZone = bootValue('system_time_zone', '') || undefined
  return new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(now)
}

export function blankDiscount(discountType, currency) {
  return {
    name: null,
    title: '',
    code: '',
    method: 'Code',
    discount_type: discountType,
    enabled: 1,
    starts_on: storeToday(),
    ends_on: null,
    value_type: 'Percentage',
    value: 10,
    maximum_discount: 0,
    fixed_applies_to: 'Each Item',
    currency,
    tiered: 0,
    tiers: [],
    applies_to: 'All Products',
    exclude_sale_items: 0,
    targets: [],
    buy_requirement: 'Quantity',
    buy_value: 2,
    uses_per_order: 0,
    get_quantity: 1,
    get_value_type: 'Free',
    get_value: 0,
    delivery_options: '',
    shipping_percentage: 100,
    maximum_shipping_rate: 0,
    minimum_requirement: 'None',
    minimum_subtotal: 0,
    minimum_quantity: 0,
    payment_condition: 'Any',
    eligibility: 'Everyone',
    customer_groups: [],
    customers: [],
    // A free-shipping offer is meant to sit beside the store's other discounts.
    combines_with_product: discountType === 'Free Shipping' ? 1 : 0,
    combines_with_order: discountType === 'Free Shipping' ? 1 : 0,
    combines_with_shipping: 1,
    usage_limit: 0,
    once_per_customer: 0,
    budget: 0,
    campaign: null,
    discount_account: null,
    generated_codes: 0,
    generated_codes_used: 0,
    performance: null,
  }
}

const isPercentage = (discount) => discount.value_type === 'Percentage'
const amountOff = (discount, value) => (isPercentage(discount) ? `${Number(value)}%` : moneyIn(value, discount.currency))
const isTiered = (discount) => Boolean(discount.discount_type === 'Amount Off Order' && discount.tiered && discount.tiers?.length)
const isStorewide = (discount) => discount.applies_to === 'All Products'
const listOf = (parts, type = 'conjunction') => new Intl.ListFormat([language, 'en-US'], { type }).format(parts)

/** What the shopper gets, in one phrase. */
export function offerLine(discount) {
  if (discount.discount_type === 'Buy X Get Y') return buyXGetYLine(discount)
  if (discount.discount_type === 'Free Shipping') {
    return discount.shipping_percentage >= 100 ? __('Free shipping') : __('{0}% off shipping', [discount.shipping_percentage])
  }
  if (isTiered(discount)) {
    const best = Math.max(...discount.tiers.map((tier) => Number(tier.value)))
    return __('Up to {0} off, by spend', [amountOff(discount, best)])
  }
  if (!Number(discount.value)) return isPercentage(discount) ? __('No percentage yet') : __('No amount yet')
  const value = amountOff(discount, discount.value)
  if (discount.discount_type === 'Amount Off Order') return __('{0} off the order', [value])
  if (isPercentage(discount)) return percentageOffScope(discount, value)
  return discount.fixed_applies_to === 'Once Per Order' ? __('{0} off once per order', [value]) : __('{0} off each product', [value])
}

function percentageOffScope(discount, value) {
  if (discount.applies_to === 'Specific Collections') return __('{0} off chosen collections', [value])
  if (discount.applies_to === 'Specific Brands') return __('{0} off chosen brands', [value])
  return isStorewide(discount) ? __('{0} off all products', [value]) : __('{0} off chosen products', [value])
}

function buyXGetYLine(discount) {
  const money = (value) => moneyIn(value, discount.currency)
  const get = discount.get_quantity
  if (discount.buy_requirement === 'Amount') {
    const spend = money(discount.buy_value)
    if (discount.get_value_type === 'Free') return __('Spend {0}, get {1} free', [spend, get])
    if (discount.get_value_type === 'Percentage') return __('Spend {0}, get {1} at {2}% off', [spend, get, discount.get_value])
    return __('Spend {0}, get {1} at {2} off each', [spend, get, money(discount.get_value)])
  }
  const buy = discount.buy_value
  if (discount.get_value_type === 'Free') return __('Buy {0}, get {1} free', [buy, get])
  if (discount.get_value_type === 'Percentage') return __('Buy {0}, get {1} at {2}% off', [buy, get, discount.get_value])
  return __('Buy {0}, get {1} at {2} off each', [buy, get, money(discount.get_value)])
}

const tierLine = (discount, tier) =>
  Number(tier.minimum_subtotal)
    ? __('{0} off from {1}', [amountOff(discount, tier.value), moneyIn(tier.minimum_subtotal, discount.currency)])
    : __('{0} off any order', [amountOff(discount, tier.value)])

const bySpend = (first, second) => Number(first.minimum_subtotal) - Number(second.minimum_subtotal)
// In the order Save keeps them, whatever order they were typed in.
const tierLines = (discount) =>
  isTiered(discount) ? [...discount.tiers].sort(bySpend).map((tier) => tierLine(discount, tier)) : []

const hasCap = (discount) =>
  ['Amount Off Products', 'Amount Off Order'].includes(discount.discount_type) && isPercentage(discount) && Number(discount.maximum_discount)

const capLine = (discount) => (hasCap(discount) ? __('Up to {0} off', [moneyIn(discount.maximum_discount, discount.currency)]) : null)

function scopeLine(discount) {
  if (discount.discount_type !== 'Amount Off Products' || isStorewide(discount)) return null
  const names = targetNames(discount, 'Applies To')
  return names ? __('Only {0}', [names]) : null
}

/** One or two names in full, a longer list as its first and a count, none as null. */
function nameList(names) {
  if (!names.length) return null
  return names.length <= 2 ? listOf(names) : __('{0} and {1} more', [names[0], names.length - 1])
}

const targetNames = (discount, role) =>
  nameList(scopedTargets(discount).filter((row) => row.role === role).map((row) => row.title || row.target))

function buyXGetYProductLines(discount) {
  if (discount.discount_type !== 'Buy X Get Y') return []
  const buys = targetNames(discount, 'Buys')
  const gets = targetNames(discount, 'Gets')
  const uses = Number(discount.uses_per_order)
  const perOrder =
    discount.buy_requirement === 'Amount'
      ? __('Once per order')
      : uses && (uses === 1 ? __('Once per order') : __('Up to {0} times per order', [count(uses)]))
  return [
    buys && __('Buys: {0}', [buys]),
    gets && __('Gets: {0}', [gets]),
    perOrder,
  ]
}

// Which deliveries it covers, since one outside them gets nothing.
function deliveryLines(discount) {
  if (discount.discount_type !== 'Free Shipping') return []
  const options = nameList((discount.delivery_options ?? '').split('\n').map((name) => name.trim()).filter(Boolean))
  return [
    options && __('Only on {0}', [options]),
    Number(discount.maximum_shipping_rate) && __('Only when delivery costs up to {0}', [moneyIn(discount.maximum_shipping_rate, discount.currency)]),
  ]
}

export function minimumLine(discount) {
  if (discount.minimum_requirement === 'Subtotal' && Number(discount.minimum_subtotal)) {
    return __('Orders from {0}', [moneyIn(discount.minimum_subtotal, discount.currency)])
  }
  if (discount.minimum_requirement === 'Quantity' && Number(discount.minimum_quantity)) {
    return Number(discount.minimum_quantity) === 1
      ? __('At least 1 item')
      : __('At least {0} items', [count(discount.minimum_quantity)])
  }
  return null
}

// A list row comes without the names, so it says only what kind of shoppers they are.
export function audienceLine(discount) {
  if (discount.eligibility === 'First Order') return __('First order only')
  if (discount.eligibility === 'Customer Groups') {
    const names = nameList((discount.customer_groups ?? []).map((row) => row.customer_group))
    return names ? __('Only {0}', [names]) : __('Chosen customer groups')
  }
  if (discount.eligibility === 'Specific Customers') {
    const names = nameList((discount.customers ?? []).map((row) => row.customer_name || row.customer))
    return names ? __('Only {0}', [names]) : __('Chosen customers')
  }
  return null
}

export function paymentLine(discount) {
  return { Prepaid: __('Prepaid orders only'), 'Cash On Delivery': __('Cash on delivery only') }[discount.payment_condition]
}

export function combinationLine(discount) {
  const kinds = [
    discount.combines_with_product && __('product'),
    discount.combines_with_order && __('order'),
    discount.combines_with_shipping && __('shipping'),
  ].filter(Boolean)
  return kinds.length ? __('Combines with {0} discounts', [listOf(kinds)]) : __('Does not combine with other discounts')
}

export function limitLines(discount) {
  return [
    Number(discount.usage_limit) === 1
      ? __('1 use in total')
      : Number(discount.usage_limit) > 1 && __('{0} uses in total', [count(discount.usage_limit)]),
    discount.once_per_customer && __('Once per customer'),
    Number(discount.budget) && __('Stops after {0} of discounts', [moneyIn(discount.budget, discount.currency)]),
  ].filter(Boolean)
}

/** When it runs, told from today: a start still to come, an end still to come, or an end gone by. */
export function dateLine(discount, today = storeToday()) {
  const { starts_on: start, ends_on: end } = discount
  if (end && end < today) return __('Ended {0}', [shortDate(end)])
  if (start && start > today) {
    return end ? dateRange(start, end) : __('Starts {0}', [shortDate(start)])
  }
  return end ? __('Ends {0}', [shortDate(end)]) : null
}

// Asked for but not chosen yet, an audience is not a rule to sum up.
const hasAudience = ({ eligibility, customer_groups: groups, customers }) =>
  !(eligibility === 'Customer Groups' && !groups.length) && !(eligibility === 'Specific Customers' && !customers.length)

export function summaryLines(discount) {
  return [
    ...(isTiered(discount) ? tierLines(discount) : [offerLine(discount)]),
    capLine(discount),
    scopeLine(discount),
    ...buyXGetYProductLines(discount),
    ...deliveryLines(discount),
    minimumLine(discount),
    discount.exclude_sale_items && ['Amount Off Products', 'Amount Off Order'].includes(discount.discount_type) && __('Not on items already on sale'),
    hasAudience(discount) && audienceLine(discount),
    paymentLine(discount),
    ...limitLines(discount),
    combinationLine(discount),
    dateLine(discount) ?? __('No end date'),
  ].filter(Boolean)
}

/** When a new discount reaches shoppers, which its Create button does not say. */
export const launchLine = (discount) =>
  discount.starts_on > storeToday() ? __('Goes live on {0}', [shortDate(discount.starts_on)]) : __('Goes live when you create it')

/** The list row's second line: the offer, then the one fact most likely to be looked for. */
export const listFacts = (discount) =>
  [offerLine(discount), dateLine(discount) ?? minimumLine(discount) ?? audienceLine(discount)].filter(Boolean)

export const listLine = (discount) => listFacts(discount).join(' · ')

const hasTarget = (discount, role) => scopedTargets(discount).some((row) => row.role === role)

function percentageProblem(value) {
  return Number(value) > 0 && Number(value) <= 100 ? null : __('Enter a percentage from 1 to 100.')
}

const valueProblem = (type, value) =>
  type === 'Percentage' ? percentageProblem(value) : Number(value) > 0 ? null : __('Enter an amount.')

// Two tiers from the same spend: only one could ever apply, so the later one is asked to move.
function tierSpendProblems(tiers) {
  const spends = tiers.map((tier) => Number(tier.minimum_subtotal) || 0)
  return spends.map((spend, index) => (spends.indexOf(spend) < index ? __('Enter a different spend amount for this tier.') : null))
}

// The server keeps these as whole numbers, so 0.5 would be saved as 0: no limit at all.
const isWhole = (value) => Number.isInteger(Number(value)) && Number(value) >= 0
const quantityProblem = (value) => (isWhole(value) && Number(value) ? null : __('Enter a whole quantity of 1 or more.'))
const usesProblem = (value) => (isWhole(value) ? null : __('Enter a whole number, or leave it empty for no limit.'))

function offerProblems(discount) {
  if (discount.discount_type === 'Buy X Get Y') {
    return {
      buy_value: discount.buy_requirement === 'Quantity' ? quantityProblem(discount.buy_value) : Number(discount.buy_value) > 0 ? null : __('Enter an amount.'),
      buys: hasTarget(discount, 'Buys') ? null : __('Choose the products to buy.'),
      get_quantity: quantityProblem(discount.get_quantity),
      uses_per_order: discount.buy_requirement === 'Amount' ? null : usesProblem(discount.uses_per_order),
      gets: hasTarget(discount, 'Gets') ? null : __('Choose the products they get.'),
      get_value: discount.get_value_type === 'Free' ? null : valueProblem(discount.get_value_type, discount.get_value),
    }
  }
  if (discount.discount_type === 'Free Shipping') return { shipping_percentage: percentageProblem(discount.shipping_percentage) }
  if (discount.discount_type === 'Amount Off Order' && discount.tiered) {
    if (!discount.tiers.length) return { tiers: [] }
    const tierProblems = discount.tiers.map((tier) => valueProblem(discount.value_type, tier.value))
    const spendProblems = tierSpendProblems(discount.tiers)
    return { tiers: tierProblems.some(Boolean) ? tierProblems : null, tier_spends: spendProblems.some(Boolean) ? spendProblems : null }
  }
  return {
    value: valueProblem(discount.value_type, discount.value),
    targets:
      discount.discount_type !== 'Amount Off Products' || discount.applies_to === 'All Products' || hasTarget(discount, 'Applies To')
        ? null
        : __('Choose at least one, or pick All products.'),
  }
}

function minimumProblem(discount) {
  if (discount.discount_type === 'Buy X Get Y') return null
  if (discount.minimum_requirement === 'Subtotal') {
    const subtotal = Number(discount.minimum_subtotal)
    if (!Number.isFinite(subtotal) || subtotal <= 0) return __('Enter a minimum amount above zero.')
  }
  if (discount.minimum_requirement === 'Quantity' ) return quantityProblem(discount.minimum_quantity)
  return null
}

function endDateProblem({ starts_on: start, ends_on: end }) {
  if (end === '') return __('Pick an end date, or remove it.')
  return end && start > end ? __('The end date is before the start date.') : null
}

function codeProblem(discount, savedCode) {
  if (discount.method !== 'Code' || discount.code?.trim()) return null
  // Blank would leave the saved code working, so it can be replaced but not cleared.
  if (savedCode) return __('Enter a code to replace {0}.', [savedCode])
  return discount.generated_codes ? null : __('Enter a code, or generate one.')
}

/** Field problems found before a save, keyed by field; an empty object means it can be sent. */
export function validateDiscount(discount, savedCode = null) {
  const isCode = discount.method === 'Code'
  const problems = {
    code: codeProblem(discount, savedCode),
    title: !isCode && !discount.title?.trim() ? __('Enter a name shoppers will see.') : null,
    ...offerProblems(discount),
    ends_on: endDateProblem(discount),
    minimum: minimumProblem(discount),
    usage_limit: usesProblem(discount.usage_limit),
    customer_groups:
      discount.eligibility === 'Customer Groups' && !discount.customer_groups.length ? __('Choose at least one group.') : null,
    customers:
      discount.eligibility === 'Specific Customers' && !discount.customers.length ? __('Choose at least one customer.') : null,
  }
  return Object.fromEntries(Object.entries(problems).filter(([, problem]) => problem))
}

const SEARCH_DEBOUNCE_MS = 300

export function useTargetSearch(targetType, { sellable = false } = {}) {
  const query = ref('')
  const search = refDebounced(query, SEARCH_DEBOUNCE_MS)
  const results = useAdminRead('discounts.search_targets', {
    params: () => ({ target_type: toValue(targetType), search: search.value, sellable: sellable ? 1 : 0 }),
    refetch: true,
  })

  const labels = ref({})
  watch(
    () => results.data,
    (found) => {
      for (const option of found ?? []) labels.value[option.value] = option.label
    },
  )

  function optionsWith(chosen) {
    const found = results.data ?? []
    const shown = new Set(found.map((option) => option.value))
    const missing = chosen.filter((value) => value && !shown.has(value))
    return [...found, ...missing.map((value) => ({ label: labels.value[value] ?? value, value }))]
  }

  return { query, results, labels, optionsWith }
}

const { attempt, call } = createAdminCaller('discounts.')

// Quiet: the page shows a failed read itself, and marks a refused save on its field.
export const getDiscount = (name) => attempt('get_discount', { name }, { quiet: true })
export const saveDiscount = (discount) => attempt('save_discount', { discount: toPayload(discount) }, { quiet: true })

// The server refuses a code on an automatic discount, so one typed before the switch stays behind.
export function toPayload(discount) {
  if (!discount.targets) return discount
  return { ...discount, code: discount.method === 'Code' ? discount.code : null, targets: scopedTargets(discount) }
}

// delete_discount answers nothing, so success is the absence of an error, not a truthy answer.
export const deleteDiscount = async (name) => !(await attempt('delete_discount', { name })).error
export const createCodes = (name, count, prefix) => call('create_codes', { name, count, prefix })
// Quiet too: a form without its choices would offer less than the store has, so the page says it failed.
export const getEditorOptions = () => attempt('get_editor_options', {}, { quiet: true })

export function codesDownloadUrl(name) {
  return `${methodUrl('discounts.download_codes')}?name=${encodeURIComponent(name)}`
}
