/** Scrolls an element into view, gliding unless the person asked for less motion. */
export function revealInPage(element, block = 'nearest') {
  const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  element?.scrollIntoView({ block, behavior: calm ? 'auto' : 'smooth' })
}
