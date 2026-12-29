// When a focused element leaves the screen, focus falls to an ancestor of its container. Focus the
// user moved elsewhere is left alone.
export function focusIfLost(container, target) {
  if (container && document.activeElement.contains(container)) target?.focus()
}
