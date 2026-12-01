import { PLACEHOLDER_ATTRIBUTE, newProductPageOption } from './product.js'

// The storefront pages a new product makes: one per value of its first option, named as
// catalog.create_product names them, or a single page when nothing groups the variants.
export function previewPages(title, optionRows) {
  const name = title.trim()
  const pageOption = newProductPageOption(optionRows)
  if (pageOption.attribute === PLACEHOLDER_ATTRIBUTE) return [{ key: PLACEHOLDER_ATTRIBUTE, value: '', title: name }]
  return pageOption.values.map((value) => ({
    key: `${pageOption.attribute}:${value}`,
    value,
    title: [name, value].filter(Boolean).join(' - '),
  }))
}

// What a shopper picks on one of those pages: every value of the other options, combined.
export function pageChoices(optionRows) {
  const pageOption = newProductPageOption(optionRows)
  const rows = optionRows.filter((row) => row.attribute !== pageOption.attribute && row.values.length)
  if (!rows.length) return { label: '', combos: [] }
  const combos = rows.reduce((list, row) => list.flatMap((combo) => row.values.map((value) => [...combo, value])), [[]])
  return { label: rows.map((row) => row.attribute).join(' · '), combos: combos.map((combo) => combo.join(' · ')) }
}
