// Each report route and the Insights dashboard Commera ships for it (commera_ecommerce/insights_workbook).
export const INSIGHTS_DASHBOARDS = {
  sales: 'commera-sales',
  storefront: 'commera-storefront',
  inventory: 'commera-inventory',
  customers: 'commera-customers',
}

// The island reports its actions (refresh, open in Insights) for the host to draw. An `href` one leaves Commera.
export function toMenuOptions(actions) {
  return actions.map(({ label, icon, href, onClick }) => ({
    label,
    icon: icon ? `lucide-${icon}` : undefined,
    onClick: href ? () => window.open(href, '_blank', 'noopener') : onClick,
  }))
}

// A store with no orders still answers with a full row per month, every figure zero,
// so emptiness means "no value anywhere in the series", not "no rows".
export function hasValues(rows, ...fields) {
  return rows.some((row) => fields.some((field) => Number(row[field]) > 0))
}
