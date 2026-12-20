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
    title: name,
  }))
}

// What a shopper picks on one of those pages: every value of the other options, combined.
export function pageChoices(optionRows, limit = Infinity) {
  const pageOption = newProductPageOption(optionRows)
  const rows = optionRows.filter((row) => row.attribute !== pageOption.attribute && row.values.length)
  if (!rows.length) return { label: '', combos: [] }
  const combos = takeCombinations(rows, limit)
  return { label: rows.map((row) => row.attribute).join(' · '), combos: combos.map((combo) => combo.join(' · ')) }
}

export function pageChoiceCount(optionRows) {
  const pageOption = newProductPageOption(optionRows)
  const rows = optionRows.filter((row) => row.attribute !== pageOption.attribute && row.values.length)
  return rows.length ? rows.reduce((total, row) => total * row.values.length, 1) : 0
}

function takeCombinations(rows, limit) {
  let list = [[]]
  for (const row of rows) {
    const next = []
    for (const combo of list) {
      for (const value of row.values) {
        next.push([...combo, value])
        if (next.length >= limit) break
      }
      if (next.length >= limit) break
    }
    list = next
  }
  return list
}
