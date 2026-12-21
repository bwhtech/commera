/** Declarative column specs for ResourceList, turned into frappe-ui/list grid tracks and visibility classes. */

export const BREAKPOINTS = ['base', 'sm', 'md', 'lg', 'xl']

// Whole class names, so Tailwind's scanner finds every one of them in this file.
export const HIDE_BELOW_CLASSES = {
  sm: 'max-sm:hidden',
  md: 'max-md:hidden',
  lg: 'max-lg:hidden',
  xl: 'max-xl:hidden',
}

const DEFAULT_WIDTH = 'minmax(0,1fr)'

const tierIndex = (breakpoint) => Math.max(0, BREAKPOINTS.indexOf(breakpoint))

export function visibleColumns(columns = []) {
  return columns.filter((column) => column && !column.hidden)
}

export function columnClass(column) {
  return [HIDE_BELOW_CLASSES[column?.hideBelow], column?.class].filter(Boolean).join(' ')
}

export function isVisibleAt(column, breakpoint) {
  return !column.hideBelow || tierIndex(breakpoint) >= tierIndex(column.hideBelow)
}

/** A column's track at `breakpoint`: a plain width, or the nearest width set at or below it. */
export function widthAt(column, breakpoint) {
  const { width } = column
  if (!width) return DEFAULT_WIDTH
  if (typeof width === 'string') return width
  for (let index = tierIndex(breakpoint); index >= 0; index -= 1) {
    const value = width[BREAKPOINTS[index]]
    if (value) return value
  }
  return DEFAULT_WIDTH
}

/** The List `:columns` value: one tier per breakpoint where the tracks change, or a plain array. */
export function buildGridColumns(columns = []) {
  const shown = visibleColumns(columns)
  const tiers = {}
  let previous = null
  for (const breakpoint of BREAKPOINTS) {
    const tracks = shown.filter((column) => isVisibleAt(column, breakpoint)).map((column) => widthAt(column, breakpoint))
    const key = tracks.join(' ')
    if (key === previous) continue
    tiers[breakpoint] = tracks
    previous = key
  }
  const names = Object.keys(tiers)
  return names.length === 1 ? tiers.base : tiers
}

/** How many cells a row shows at `breakpoint`, read from `gridColumns` when given, else derived. */
export function skeletonColumnCount(columns = [], gridColumns = null, breakpoint = 'base') {
  const grid = gridColumns ?? buildGridColumns(columns)
  if (Array.isArray(grid)) return grid.length
  for (let index = tierIndex(breakpoint); index >= 0; index -= 1) {
    const tracks = grid?.[BREAKPOINTS[index]]
    if (tracks?.length) return tracks.length
  }
  return visibleColumns(columns).filter((column) => isVisibleAt(column, breakpoint)).length || 1
}
