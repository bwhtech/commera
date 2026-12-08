import { computed, unref } from 'vue'
import { bootValue } from './boot.js'
import { AMERICAN_SPELLING, createSpelling } from './spelling.js'
import { __ } from './translation.js'

// An Item's code and name are 140-character columns, and a product is named after its title, so a
// longer title is refused by the server in ERPNext's words. Say it on the field first.
export const TITLE_MAX_LENGTH = 140

export const storeSpelling = bootValue('english_spelling', AMERICAN_SPELLING)
export const englishSpelling = createSpelling(bootValue('spelling_words', {}))

export const sameName = (left, right) => englishSpelling.fold(left) === englishSpelling.fold(right)

export function matchOptionsToQuery(options, query, shownValues = []) {
  const typed = query.trim()
  if (!typed) return options
  const typedSpelling = englishSpelling.spellingOf(typed)
  const foldedQuery = englishSpelling.fold(typed)
  const matchOption = (option) => {
    if (option.type === 'custom') return option
    const label = option.respell && typedSpelling ? englishSpelling.toSpelling(option.label, typedSpelling) : option.label
    const matches =
      shownValues.includes(option.value) ||
      label.toLowerCase().includes(typed.toLowerCase()) ||
      englishSpelling.fold(label).includes(foldedQuery)
    if (!matches) return null
    return label === option.label ? option : { ...option, label, value: label }
  }
  return options.flatMap((option) => {
    if (!option.options) return [matchOption(option)].filter(Boolean)
    const matched = option.options.map(matchOption).filter(Boolean)
    return matched.length ? [{ ...option, options: matched }] : []
  })
}

export function titleLengthError(title, max = TITLE_MAX_LENGTH) {
  return (title ?? '').trim().length > max ? __('Use {0} characters or fewer for the title.', [max]) : ''
}

// A new product also names records after its title: "<title> <option>" for its option list and
// "<title> - <value>" for each value's page. The longest of those must fit in 140 too, so the limit
// at creation depends on the option and its values (no option is "Title" with "Standard").
export function newProductTitleLimit(attribute, values) {
  const suffixes = [` ${attribute}`, ...values.map((value) => ` - ${value}`)]
  return TITLE_MAX_LENGTH - Math.max(...suffixes.map((suffix) => suffix.length))
}

// What a shopper is actually charged for a priced row (a size, or a pricing-screen row): the
// storefront reads the sale price list and only falls back to the default one when there is no
// row there at all — commera/product_detail.py's get_product_detail and commera/api/cart.py's
// get_cart_price both resolve it that way. So the test is "a sale rate exists", never
// "sale_rate < default_rate": the two are equal for the whole life of a discount that has been
// levelled off, and reading that as "no sale" hands back the struck-through price and edits a
// field nobody is charged on.
export function shownPrice(rated) {
  return rated?.sale_rate ?? rated?.default_rate ?? 0
}

// The struck-through reference, which says nothing once it is not above what is charged.
export function compareAtPrice(rated) {
  const compareAt = rated?.default_rate
  return compareAt != null && compareAt > shownPrice(rated) ? compareAt : null
}

// The two price inputs a seller edits: Price, what the customer pays (sale_rate), and the optional
// Original price shown crossed out next to it (default_rate). Every price form reads and writes
// through these three, so the label-to-rate mapping lives here only.
export function priceInputs(rated) {
  return { price: rated?.sale_rate ?? rated?.default_rate ?? null, originalPrice: compareAtPrice(rated) }
}

export const SPEC_FIELDS = ['weight', 'length', 'width', 'height']

export function sharedValues(sizes) {
  const rows = sizes.map((size) => ({
    ...priceInputs(size),
    ...Object.fromEntries(SPEC_FIELDS.map((field) => [field, size[field] || null])),
  }))
  const values = {}
  const varies = []
  for (const field of ['price', 'originalPrice', ...SPEC_FIELDS]) {
    const distinct = new Set(rows.map((row) => row[field] ?? null))
    values[field] = distinct.size === 1 ? [...distinct][0] : null
    if (distinct.size > 1) varies.push(field)
  }
  return { values, varies }
}

export function hasPrice(rate) {
  return rate != null && rate !== '' && Number(rate) > 0
}

export function isOriginalPriceValid({ price, originalPrice }) {
  return !hasPrice(originalPrice) || Number(originalPrice) > Number(price)
}

export function originalPriceError(inputs) {
  return isOriginalPriceValid(inputs) ? '' : __('Must be lower than the price.')
}

// An empty Original price writes the price to both lists: Item Prices cannot be deleted through
// the API, and equal rates show nothing crossed out.
export function priceInputRates({ price, originalPrice }) {
  const charged = Number(price)
  return { default_rate: hasPrice(originalPrice) ? Number(originalPrice) : charged, sale_rate: charged }
}

// ponytail: the pre-rename shape ({ price: crossed-out, discountedPrice: charged }) for the screens
// not yet moved to priceInputs; delete these three once nothing imports them.
export function priceFields(rated) {
  const inputs = priceInputs(rated)
  return { price: inputs.originalPrice, discountedPrice: inputs.price }
}

export function isPriceValid({ price, discountedPrice }) {
  return isOriginalPriceValid({ price: discountedPrice, originalPrice: price })
}

export function priceRates({ price, discountedPrice }) {
  return priceInputRates({ price: discountedPrice, originalPrice: price })
}

// One wording for a stock count on every product screen, zero included: "0 in stock" is honest and
// countable where "No stock yet" and a bare "0" each said it differently.
export function stockLabel(count) {
  return __('{0} in stock', [count ?? 0])
}

export const PLACEHOLDER_ATTRIBUTE = 'Title'
export const PLACEHOLDER_OPTION = 'Standard'
export const PLACEHOLDER_SIZE = 'One Size'

export function newProductPageOption(optionRows) {
  const [firstOption] = optionRows
  const sizesOnly = optionRows.length === 1 && firstOption.attribute === 'Size'
  return firstOption?.values.length && !sizesOnly
    ? firstOption
    : { attribute: PLACEHOLDER_ATTRIBUTE, values: [PLACEHOLDER_OPTION] }
}

// Sizes come from catalog.get_product's `size_order`, the store's Size attribute order, whenever the
// product carries it: two sparse colors (Red S/M, Blue S/L) do not hold enough to place M against L.
export function productOptions(product) {
  const options = [...new Set(product.variants.map((variant) => variant.option))]
  const sizes = product.size_order ?? mergeOrderedSizes(product.variants.map((variant) => variant.sizes.map((size) => size.size)))
  return {
    options: options.filter((option) => option !== PLACEHOLDER_OPTION),
    sizes: sizes.filter((size) => size !== PLACEHOLDER_SIZE),
  }
}

// The fallback for a product shape without `size_order`. Each color lists its sizes in the Size
// attribute's order, but a sparse color skips some. A plain union would put White's S after Black's
// M and L; slotting each unseen size in just after the size it follows in its own list keeps the
// attribute order wherever the colors overlap.
export function mergeOrderedSizes(lists) {
  const merged = []
  for (const list of lists) {
    let cursor = 0
    for (const size of list) {
      const index = merged.indexOf(size)
      if (index === -1) merged.splice(cursor++, 0, size)
      else cursor = index + 1
    }
  }
  return merged
}

// A catalog.get_products row's variants: every colour × size a shopper can buy. A product with no
// options is the one hidden Standard row with its one hidden size, and has none.
export function listedVariantCount(product) {
  const rows = product.variants ?? []
  const isSingleItem = rows.length === 1 && rows[0].option === PLACEHOLDER_OPTION && rows[0].size_count <= 1
  return isSingleItem ? 0 : rows.reduce((total, row) => total + row.size_count, 0)
}

// Everything the product screen needs to summarise a product at a glance,
// derived from catalog.get_product's real shape: a product's sellable units
// are its variants' *sizes* (Color Size Item rows), not the variants
// themselves — a variant (Style Attribute Variant) is one option like a
// colour, and each of its sizes carries its own price and stock.
export function useProductStats(source) {
  return computed(() => {
    const product = unref(source)
    const sizes = product.variants.flatMap((variant) =>
      variant.sizes.map((size) => ({ ...size, variant })),
    )

    const onHand = sizes.reduce((sum, size) => sum + (size.stock ?? 0), 0)
    const committed = sizes.reduce((sum, size) => sum + (size.committed ?? 0), 0)
    // The range a shopper sees, so it reads the charged rate too — a size priced on the sale
    // list alone has no default_rate at all and would otherwise drop out of the range entirely.
    // A rate of 0 is a price never set, like a missing one (hasPrice): counted, it would turn the
    // range into "₹0 – ₹999" where the rows say "No price".
    const rates = sizes.map((size) => shownPrice(size)).filter(hasPrice)

    const sales = product.recent_sales ?? { units_sold: 0, order_count: 0, revenue: 0 }

    return {
      priceLow: rates.length ? Math.min(...rates) : null,
      priceHigh: rates.length ? Math.max(...rates) : null,
      variantCount: product.variants.length,
      sizeCount: sizes.length,
      onHand,
      committed,
      available: onHand - committed,
      outOfStock: sizes.filter((size) => (size.stock ?? 0) <= 0).length,
      lowStock: sizes.filter((size) => (size.stock ?? 0) > 0 && (size.stock ?? 0) <= 5).length,
      unitsSold: sales.units_sold,
      revenue: sales.revenue,
      orderCount: sales.order_count,
      // Lowest-stock sizes first — the rows a merchant actually needs to act on.
      lowVariants: sizes
        .filter((size) => (size.stock ?? 0) <= 5)
        .sort((a, b) => (a.stock ?? 0) - (b.stock ?? 0))
        .slice(0, 4)
        .map((size) => ({
          id: size.item_code,
          title: `${size.variant.option} · ${size.size}`,
          image: size.variant.images?.[0],
          stock: size.stock,
        })),
    }
  })
}
