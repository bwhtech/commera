import { nextTick, onBeforeUnmount, ref, toValue, watch } from 'vue'

const TYPING_SELECTOR = 'input, textarea, select, [contenteditable="true"], [contenteditable=""]'
const CONTROL_SELECTOR = 'button, a[href], [role="button"], [role="switch"]'
const OVERLAY_SELECTOR = '[role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"]'
// A menu or listbox can sit in the page for good; it only takes the keys while open.
const OPEN_OVERLAY_SELECTOR =
  '[role="dialog"], [role="alertdialog"], [role="menu"][data-state="open"], [role="listbox"][data-state="open"]'

/** True when a key press belongs to a field or an open overlay, so the list must leave it alone. */
export function isInteractiveTarget(target, root = globalThis.document) {
  if (target?.closest?.(TYPING_SELECTOR) || target?.isContentEditable) return true
  if (target?.closest?.(OVERLAY_SELECTOR)) return true
  return Boolean(root?.querySelector?.(OPEN_OVERLAY_SELECTOR))
}

/** True when Enter belongs to a focused control rather than the keyboard-highlighted row. */
export function shouldIgnoreEnter(target) {
  const control = target?.closest?.(CONTROL_SELECTOR)
  if (!control) return false
  return !control.matches?.('[data-slot="list-row"][data-keyboard-row]')
}

/** The key `delta` rows from `currentKey`, held at either end; with no current row, +1 starts at the top. */
export function stepRowKey(keys, currentKey, delta) {
  if (!keys.length) return null
  const index = currentKey == null ? -1 : keys.indexOf(currentKey)
  if (index < 0) return delta < 0 ? keys[keys.length - 1] : keys[0]
  return keys[Math.min(Math.max(index + delta, 0), keys.length - 1)]
}

/**
 * j/k or the arrow keys move a highlighted row, Enter opens it (Cmd/Ctrl for a new tab), Escape lets go.
 * `enabled` is a ref or getter; pass false on phones, where there is no keyboard to drive it.
 */
export function useListKeyboard({ container, rows, rowKey = 'name', enabled = true, onOpen }) {
  const activeKey = ref(null)
  const keyOf = (row) => String(row?.[rowKey])
  const keys = () => (toValue(rows) ?? []).map(keyOf)
  const clear = () => (activeKey.value = null)

  function scrollToActive() {
    nextTick(() => {
      const root = toValue(container) ?? globalThis.document
      root?.querySelector?.('[data-keyboard-row]')?.scrollIntoView?.({ block: 'nearest' })
    })
  }

  function move(event, delta) {
    const next = stepRowKey(keys(), activeKey.value, delta)
    if (next == null) return
    event.preventDefault()
    activeKey.value = next
    scrollToActive()
  }

  function onKeydown(event) {
    if (!toValue(enabled) || event.defaultPrevented || event.altKey) return
    if (isInteractiveTarget(event.target)) return
    const plain = !event.metaKey && !event.ctrlKey
    if (plain && (event.key === 'j' || event.key === 'ArrowDown')) return move(event, 1)
    if (plain && (event.key === 'k' || event.key === 'ArrowUp')) return move(event, -1)
    if (event.key === 'Enter' && shouldIgnoreEnter(event.target)) return
    if (event.key === 'Enter' && activeKey.value != null) {
      const row = (toValue(rows) ?? []).find((candidate) => keyOf(candidate) === activeKey.value)
      if (!row) return
      event.preventDefault()
      onOpen?.(row, { newTab: event.metaKey || event.ctrlKey })
      return
    }
    if (event.key === 'Escape' && activeKey.value != null) clear()
  }

  function onFocusIn(event) {
    if (activeKey.value == null) return
    const row = event.target?.closest?.('[data-slot="list-row"]')
    if (row && !row.matches?.('[data-keyboard-row]')) clear()
  }

  watch(
    () => keys(),
    (next) => {
      if (activeKey.value != null && !next.includes(activeKey.value)) clear()
    },
  )
  watch(
    () => Boolean(toValue(enabled)),
    (on) => {
      if (!on) clear()
    },
  )

  if (typeof window !== 'undefined') {
    window.addEventListener('keydown', onKeydown)
    window.addEventListener('focusin', onFocusIn)
    onBeforeUnmount(() => {
      window.removeEventListener('keydown', onKeydown)
      window.removeEventListener('focusin', onFocusIn)
    })
  }

  return { activeKey, clear }
}
