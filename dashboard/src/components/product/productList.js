import { __ } from '../../data/translation.js'

/** The Products list's rules: what each tab asks the server, which rows earn a badge, and how stock reads. */

export const PRODUCT_TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Live'), value: 'published' },
  { label: __('Not published'), value: 'unpublished' },
  { label: __('Archived'), value: 'archived' },
]

const TAB_PARAMS = {
  all: {},
  published: { disabled: 0, published: 1 },
  unpublished: { disabled: 0, published: 0 },
  archived: { disabled: 1 },
}

export const tabParams = (tab) => TAB_PARAMS[tab] ?? TAB_PARAMS.all

export const DEFAULT_SORT = { key: 'updated', direction: 'desc' }

// A column sorts low to high first, then high to low, then hands the list back to its newest-edited order.
export function nextSort(sort, key) {
  if (sort.key !== key) return { key, direction: 'asc' }
  if (sort.direction === 'asc') return { key, direction: 'desc' }
  return { ...DEFAULT_SORT }
}

const STOCK_STATUS_LABELS = { in_stock: __('In stock'), low: __('Low stock'), out: __('Out of stock') }

// Collection and stock are declared here: neither is an Item field the Filter could read from Meta.
export function filterFields(collections) {
  return [
    { fieldname: 'collection', label: __('Collection'), fieldtype: 'Select', options: collections.join('\n') },
    {
      fieldname: 'stock_status',
      label: __('Stock'),
      fieldtype: 'Select',
      options: Object.values(STOCK_STATUS_LABELS).join('\n'),
    },
  ]
}

// The Filter speaks in the labels it shows; the server takes the stock status keys.
export function toServerConditions(wire) {
  const keyFor = Object.fromEntries(Object.entries(STOCK_STATUS_LABELS).map(([key, label]) => [label, key]))
  const toKey = (value) => keyFor[value] ?? value
  return wire.map(([fieldname, operator, value]) => {
    if (fieldname !== 'stock_status' || operator === 'is') return [fieldname, operator, value]
    return [fieldname, operator, Array.isArray(value) ? value.map(toKey) : toKey(value)]
  })
}

// Live and in stock is the normal row, so it carries no badge. A tab that already says the state
// leaves it off too: on Archived, every row would say Archived.
export function productException(product, tab = 'all') {
  if (product.disabled) return tab === 'archived' ? null : { label: __('Archived'), theme: 'gray' }
  if (!product.published_count) return tab === 'unpublished' ? null : { label: __('Not published'), theme: 'gray' }
  if (product.stock_status === 'out') return { label: __('Out of stock'), theme: 'red' }
  return null
}

// The -7/-8 inks, as format.js stockTone: the only steps that pass AA for this text on both themes.
// Red means nothing can sell; amber means some variants are out or running low.
export function stockSummary(product) {
  const text = __('{0} in stock', [product.stock])
  if (product.stock_status === 'out') {
    return { text, tone: product.published_count ? 'text-ink-red-7' : 'text-ink-gray-6', note: '' }
  }
  if (product.stock_status !== 'low') return { text, tone: 'text-ink-gray-7', note: '' }
  return { text, tone: 'text-ink-amber-8', note: variantsNote(product) }
}

function variantsNote({ variants_out: out = 0, variants_low: low = 0 }) {
  if (out) return out === 1 ? __('1 variant out') : __('{0} variants out', [out])
  if (low) return low === 1 ? __('1 variant low') : __('{0} variants low', [low])
  return ''
}
