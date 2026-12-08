import { PLACEHOLDER_OPTION, PLACEHOLDER_SIZE, SPEC_FIELDS } from '../../data/product.js'
import { __ } from '../../data/translation.js'

/** The product page's rules: which variants need stock, how their stock reads, and the Shipping summary. */

// "Black · M", leaving out the placeholder halves a product without colors or sizes carries.
function variantLabel(product, variant, size) {
  const parts = [variant.option, size.size].filter((part) => part !== PLACEHOLDER_OPTION && part !== PLACEHOLDER_SIZE)
  return parts.join(' · ') || product.title
}

// Every size at or below the product's low-stock level, emptiest first.
export function lowStockRows(product) {
  const level = product.restock_level ?? 5
  return product.variants
    .flatMap((variant) => variant.sizes.map((size) => ({ variant, size })))
    .filter(({ size }) => (size.stock ?? 0) <= level)
    .sort((a, b) => (a.size.stock ?? 0) - (b.size.stock ?? 0))
    .map(({ variant, size }) => ({
      id: size.item_code,
      variant: variant.name,
      title: variantLabel(product, variant, size),
      image: variant.images?.[0],
      stock: size.stock ?? 0,
    }))
}

// Words as well as colour, so sold out and running low read apart without telling red from amber.
export function lowStockLabel(stock) {
  if (stock <= 0) return { text: __('Sold out'), tone: 'text-ink-red-7' }
  return { text: __('{0} left', [stock]), tone: 'text-ink-amber-8' }
}

export const orderWord = (count) => (count === 1 ? __('order') : __('orders'))

const isSet = (value) => Number(value) > 0

export const hasShippingSpecs = (draft, varies = []) =>
  SPEC_FIELDS.some((field) => isSet(draft[field]) || varies.includes(field))

// One line for the folded Shipping section: "0.5 kg · 30 × 20 × 5 cm", or that nothing is set.
export function shippingSummary(draft, varies = []) {
  if (!hasShippingSpecs(draft, varies)) return __('Not set')
  const box = ['length', 'width', 'height']
  const parts = []
  if (varies.includes('weight')) parts.push(__('Weight varies'))
  else if (isSet(draft.weight)) parts.push(__('{0} kg', [draft.weight]))
  if (box.some((field) => varies.includes(field))) parts.push(__('Box size varies'))
  else if (box.some((field) => isSet(draft[field]))) {
    parts.push(__('{0} cm', [box.map((field) => (isSet(draft[field]) ? draft[field] : '–')).join(' × ')]))
  }
  return parts.join(' · ')
}
