import { PLACEHOLDER_OPTION, PLACEHOLDER_SIZE, SPEC_FIELDS, priceInputRates } from '../../data/product.js'
import { __ } from '../../data/translation.js'
import { DEFAULT_LOW_STOCK_LEVEL } from './stock.js'

/** The product page's rules: which variants need stock, how their stock reads, and the Shipping summary. */

// "Black · M", leaving out the placeholder halves a product without colors or sizes carries.
function variantLabel(product, variant, size) {
  const parts = [variant.option, size.size].filter((part) => part !== PLACEHOLDER_OPTION && part !== PLACEHOLDER_SIZE)
  return parts.join(' · ') || product.title
}

// Every size at or below its own low-stock level, emptiest first.
export function lowStockRows(product) {
  if (product?.tracks_stock === false) return []
  return product.variants
    .flatMap((variant) => variant.sizes.map((size) => ({ variant, size })))
    .filter(({ size }) => (size.stock ?? 0) <= (size.restock_level ?? DEFAULT_LOW_STOCK_LEVEL))
    .sort((a, b) => (a.size.stock ?? 0) - (b.size.stock ?? 0))
    .map(({ variant, size }) => ({
      id: size.item_code,
      variant: variant.name,
      title: variantLabel(product, variant, size),
      image: variant.images?.[0],
      stock: size.stock ?? 0,
    }))
}

export const hasNoStock = (product) =>
  product?.tracks_stock !== false &&
  product.variants.every((variant) => variant.sizes.every((size) => (size.stock ?? 0) <= 0))

export const orderWord = (count) => (count === 1 ? __('order') : __('orders'))

// The variant table's narrow layout reads price and stock off the name's second line. A Status column
// takes 7rem more, so with it the columns wait for lg: beside the sidebar at md the names got no width.
export function variantTableLayout(showsStatus, showsStock = true) {
  const wideTracks = showsStock ? ['minmax(0,1fr)', '7.5rem', '5.5rem'] : ['minmax(0,1fr)', '7.5rem']
  if (showsStatus) {
    return {
      columns: { base: ['minmax(0,1fr)', 'auto', '2rem'], lg: [...wideTracks, '7rem', '2rem'] },
      compactQuery: '(max-width: 1023.98px)',
      wideOnly: 'max-lg:hidden',
      compactOnly: 'lg:hidden',
    }
  }
  return {
    columns: { base: ['minmax(0,1fr)', '2rem'], md: [...wideTracks, '2rem'] },
    compactQuery: '(max-width: 767.98px)',
    wideOnly: 'max-md:hidden',
    compactOnly: 'md:hidden',
  }
}

/** Units ordered but not shipped, in the same words on the phone summary and the single-item card. */
export const unitsToShip = (count) => (count === 1 ? __('1 unit to ship') : __('{0} units to ship', [count]))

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

// "Set one price for all": a Sale price left to vary keeps each color's own crossed-out price.
export function sharedPriceRates({ price, originalPrice }, { originalPriceVaries = false } = {}) {
  if (originalPriceVaries && originalPrice == null) return { sale_rate: Number(price) }
  return priceInputRates({ price, originalPrice })
}
