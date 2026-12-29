import { DEFAULT_LOW_STOCK_LEVEL, STOCK_TONES, stockStatus, stockTone } from '../../data/format.js'
import { __ } from '../../data/translation.js'

export { DEFAULT_LOW_STOCK_LEVEL, STOCK_TONES, stockStatus, stockTone }

// Words alongside colour so out of stock and low stock read apart without relying on hue.
export function lowStockLabel(stock) {
  if ((stock ?? 0) <= 0) return { text: __('Out of stock'), tone: STOCK_TONES.out }
  return { text: __('{0} left', [stock]), tone: STOCK_TONES.low }
}

export const stockCount = (stock) => ((stock ?? 0) <= 0 ? __('Out of stock') : String(stock))

export function stockText(stock, level) {
  const status = stockStatus(stock, level)
  if (status === 'in_stock') return __('{0} in stock', [stock])
  return lowStockLabel(stock).text
}
