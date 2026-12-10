import { __ } from '../../data/translation.js'

/** How a stock count reads on the product screens: one rule for the list, the page and the variant dialog. */

// The store default (inventory.LOW_STOCK_THRESHOLD) when the product sets no low-stock level.
export const DEFAULT_LOW_STOCK_LEVEL = 5

// The -7/-8 inks, as format.js stockTone: the only steps that pass AA for this text on both themes.
export const STOCK_TONES = { out: 'text-ink-red-7', low: 'text-ink-amber-8' }

// The server's keys (catalog.STOCK_STATUSES): nothing to sell, at or under the level, or fine.
export function stockStatus(stock, level = DEFAULT_LOW_STOCK_LEVEL) {
  const count = stock ?? 0
  if (count <= 0) return 'out'
  if (count <= (level ?? DEFAULT_LOW_STOCK_LEVEL)) return 'low'
  return 'in_stock'
}

/** Red when sold out, amber when low, '' when the caller's own ink stands. */
export const stockTone = (stock, level) => STOCK_TONES[stockStatus(stock, level)] ?? ''

// Words as well as colour, so sold out and running low read apart without telling red from amber.
export function lowStockLabel(stock) {
  if ((stock ?? 0) <= 0) return { text: __('Sold out'), tone: STOCK_TONES.out }
  return { text: __('{0} left', [stock]), tone: STOCK_TONES.low }
}

/** A size's count in a stock column: "Sold out" in place of a 0, so the empty size is not just a red digit. */
export const stockCount = (stock) => ((stock ?? 0) <= 0 ? __('Sold out') : String(stock))

/** A size's stock in a sentence: "Sold out", "{0} left" when low, as Needs stock says it, else "{0} in stock". */
export function stockText(stock, level) {
  const status = stockStatus(stock, level)
  if (status === 'in_stock') return __('{0} in stock', [stock])
  return lowStockLabel(stock).text
}
