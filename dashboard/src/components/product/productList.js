import { __ } from '../../data/translation.js'
import { STOCK_TONES } from './stock.js'

/** The Products list's rules: what each tab asks the server, which rows earn a badge, and how stock reads. */

export const PRODUCT_TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Published'), value: 'published' },
  { label: __('Not published'), value: 'unpublished', counted: true },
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

// Aligned with Stock tabs and row badges, so a chip reads "Stock is Out of stock".
const STOCK_STATUS_LABELS = { in_stock: __('In stock'), low: __('Low stock'), out: __('Out of stock') }
const LEGACY_STOCK_STATUS_KEYS = { 'Running low': 'low', 'Sold out': 'out' }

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

export function toServerConditions(wire, collections = []) {
  const keysFor = {
    stock_status: {
      ...LEGACY_STOCK_STATUS_KEYS,
      ...Object.fromEntries(Object.entries(STOCK_STATUS_LABELS).map(([key, label]) => [label, key])),
    },
    collection: Object.fromEntries(collections.map((option) => [option.label, option.value])),
  }
  return wire.map(([fieldname, operator, value]) => {
    const keyFor = keysFor[fieldname]
    if (!keyFor || operator === 'is') return [fieldname, operator, value]
    const toKey = (label) => keyFor[label] ?? label
    return [fieldname, operator, Array.isArray(value) ? value.map(toKey) : toKey(value)]
  })
}

// Live and in stock is the normal row, so it carries no badge. A tab that already says the state
// leaves it off too: on Archived, every row would say Archived.
export function productException(product, tab = 'all') {
  if (product.disabled) return tab === 'archived' ? null : { label: __('Archived'), theme: 'gray' }
  if (!product.published_count) return tab === 'unpublished' ? null : { label: __('Not published'), theme: 'gray' }
  if (product.tracks_stock !== false && product.stock_status === 'out') {
    return { label: __('Out of stock'), theme: 'red' }
  }
  return null
}

// The figure is red only when nothing can sell and amber when some variants are out or low. The line
// under it is red when a variant is sold out, since that size is turning shoppers away.
export function stockSummary(product) {
  if (product.tracks_stock === false || product.stock == null) {
    return { text: __('Not tracked'), tone: 'text-ink-gray-5', note: '', noteTone: '' }
  }
  const text = __('{0} in stock', [product.stock])
  if (product.stock_status === 'out') {
    return { text, tone: product.published_count ? STOCK_TONES.out : 'text-ink-gray-6', note: '', noteTone: '' }
  }
  if (product.stock_status !== 'low') return { text, tone: 'text-ink-gray-7', note: '', noteTone: '' }
  // When some variants are the cause, only their note is coloured: the total itself may be plenty.
  const { variants_out: out = 0, variants_low: low = 0 } = product
  if (out) {
    const note = out === 1 ? __('1 variant out') : __('{0} variants out', [out])
    return { text, tone: 'text-ink-gray-7', note, noteTone: STOCK_TONES.out }
  }
  if (!low) return { text, tone: STOCK_TONES.low, note: '', noteTone: '' }
  const note = low === 1 ? __('1 variant low') : __('{0} variants low', [low])
  return { text, tone: 'text-ink-gray-7', note, noteTone: STOCK_TONES.low }
}

/** The sort button's orders; the first is the default. The header arrows are a shortcut to the rest. */
export const SORT_CHOICES = [
  { key: 'updated', direction: 'desc', label: __('Last edited') },
  { key: 'title', direction: 'asc', label: __('Title, A to Z') },
  { key: 'stock', direction: 'asc', label: __('Stock, low to high') },
  { key: 'price', direction: 'asc', label: __('Price, low to high') },
  { key: 'price', direction: 'desc', label: __('Price, high to low') },
]
