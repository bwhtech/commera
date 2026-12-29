import { __ } from './translation.js'

export const MAX_PRODUCT_OPTIONS = 3
export const MAX_PRODUCT_VARIANTS = 10000

export function countVariants(optionRows) {
  return optionRows.length ? optionRows.reduce((total, row) => total * row.values.length, 1) : 0
}

export function emptyOptionRow(optionRows) {
  return optionRows.find((row) => !row.values.length)
}

export function variantLimitError(optionRows) {
  const count = countVariants(optionRows)
  return count > MAX_PRODUCT_VARIANTS
    ? __('These options make {0} variants. A product can have at most {1}.', [count, MAX_PRODUCT_VARIANTS])
    : ''
}

export function moveOptionRow(optionRows, fromIndex, toIndex) {
  if (toIndex < 0 || toIndex >= optionRows.length || toIndex === fromIndex) return optionRows
  const moved = [...optionRows]
  moved.splice(toIndex, 0, ...moved.splice(fromIndex, 1))
  return moved
}

export function moveOptionRowFirst(optionRows, attribute) {
  const index = optionRows.findIndex((row) => row.attribute === attribute)
  return index < 0 ? optionRows : moveOptionRow(optionRows, index, 0)
}

export function pickedColors(row) {
  return Object.fromEntries(
    row.values.filter((value) => typeof row.colors?.[value] === 'string').map((value) => [value, row.colors[value]]),
  )
}

export function optionPayload(optionRows) {
  return optionRows.map((row) => {
    const colors = pickedColors(row)
    return {
      attribute: row.attribute,
      values: row.values,
      ...(row.isNew ? { is_new: true } : {}),
      ...(Object.keys(colors).length ? { colors } : {}),
    }
  })
}

export function combinationKey(values) {
  return values.map((value) => String(value).toLowerCase()).join('\u0000')
}

function combinations(optionRows) {
  return optionRows.reduce((partial, row) => partial.flatMap((values) => row.values.map((value) => [...values, value])), [[]])
}

export function optionRowChanges({ current, live, rows }) {
  const attributes = rows.map((row) => row.attribute)
  const sameOptions =
    attributes.length === current.length && current.every((option) => attributes.includes(option.attribute))
  if (!sameOptions) return { replaces: true, added: countVariants(rows), removed: live.length }
  if (countVariants(rows) > MAX_PRODUCT_VARIANTS) return { replaces: false, added: 0, removed: 0 }

  const positions = current.map((option) => attributes.indexOf(option.attribute))
  const wanted = new Set(combinations(rows).map((values) => combinationKey(positions.map((index) => values[index]))))
  const liveKeys = new Set(live.map(combinationKey))
  return {
    replaces: false,
    added: [...wanted].filter((key) => !liveKeys.has(key)).length,
    removed: [...liveKeys].filter((key) => !wanted.has(key)).length,
  }
}

const SIZE_ORDER = ['XS', 'S', 'M', 'L', 'XL', 'XXL', 'XXXL']

function sizeRank(value) {
  const number = Number(value)
  if (String(value).trim() && Number.isFinite(number)) return [0, number]
  const letterRank = SIZE_ORDER.indexOf(String(value).trim().toUpperCase())
  return [1, letterRank === -1 ? SIZE_ORDER.length : letterRank]
}

export function sortBySize(items, getValue = (item) => item) {
  return [...items].sort((left, right) => {
    const [leftGroup, leftRank] = sizeRank(getValue(left))
    const [rightGroup, rightRank] = sizeRank(getValue(right))
    return (
      leftGroup - rightGroup ||
      leftRank - rightRank ||
      String(getValue(left)).localeCompare(String(getValue(right)), undefined, { numeric: true })
    )
  })
}
