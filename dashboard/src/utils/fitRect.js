const EDGE = 16

/** A saved window rectangle moved and shrunk to fit the viewport, so the writer never opens off screen. */
export function fitRect(rect, viewport) {
  const width = Math.min(rect.width, viewport.width - 2 * EDGE)
  const height = Math.min(rect.height, viewport.height - 2 * EDGE)
  const x = Math.min(Math.max(rect.x, EDGE), viewport.width - width - EDGE)
  const y = Math.min(Math.max(rect.y, EDGE), viewport.height - height - EDGE)
  return { x, y, width, height }
}
