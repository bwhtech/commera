/**
 * The router path of a plain click on a link to a dashboard page, or null for a click the browser should handle.
 * Inside an island the event's target is the island itself, so the link comes from the composed path.
 */
export function clickedDashboardPath(event, base, origin = window.location.origin) {
  if (event.defaultPrevented || event.button !== 0) return null
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return null

  const link = event.composedPath().find((node) => node.localName === 'a' && node.href)
  if (!link || (link.target && link.target !== '_self') || link.hasAttribute('download')) return null
  if (link.origin !== origin || !`${link.pathname}/`.startsWith(`${base}/`)) return null
  return `${link.pathname.slice(base.length) || '/'}${link.search}${link.hash}`
}
