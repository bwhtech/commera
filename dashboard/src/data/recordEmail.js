import { nextTick } from 'vue'
import { toast } from 'frappe-ui'
import { closeEmail, emailDraftPreview, emailWriterState, openEmail } from '@framework/ui/components/Composer'
import { bootValue, storeName } from './boot'
import { fitRect } from '../utils/fitRect'
import { __ } from './translation'

/** The subject a new email to a customer starts with. */
export function emailSubject(doctype, doc) {
  if (doctype === 'Sales Order') return __('Your order {0}', [doc.name])
  if (doctype === 'Customer') return __('A note from {0}', [storeName.value || __('our store')])
  return ''
}

/** Opens the email writer on a record, addressed to the customer. */
export function emailCustomer(doctype, name, email) {
  openEmail(doctype, name, { to: email ? [email] : [] })
}

/**
 * Escape inside the email writer hides it and keeps the draft, and a toast says so. The shared editor's own Escape
 * empties the message, which loses a half-written email. An open menu or list handles Escape first.
 */
export function closeEmailOnEscape(event) {
  if (event.key !== 'Escape' || !event.target?.closest?.('[data-email-writer]')) return
  if (document.querySelector('[role="listbox"], [role="menu"], [data-tippy-root]')) return
  event.preventDefault()
  event.stopPropagation()
  const { doctype, name } = emailWriterState
  closeEmail()
  // Nothing on the page shows that the draft survived, so say it once.
  nextTick(() => {
    if (!emailDraftPreview(doctype, name)) return
    toast.info(__('Draft kept'), { action: { label: __('Open'), onClick: () => openEmail(doctype, name) } })
  })
}

/**
 * frappe-ui's FloatingWindow restores the desktop position it saved without checking it still fits,
 * so a writer last used at 1440 px opens outside a tablet's screen. Refit the stored rectangle
 * before the writer mounts. The key is RecordEmailWindow's own.
 */
export function fitEmailWindow() {
  const key = `framework-ui-email-window-${bootValue('user', '')}`
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? 'null')
    if (!saved?.rect) return
    const rect = fitRect(saved.rect, { width: window.innerWidth, height: window.innerHeight })
    localStorage.setItem(key, JSON.stringify({ ...saved, rect }))
  } catch {
    // No storage (private mode): FloatingWindow falls back to its default corner.
  }
}

/**
 * An open floating writer keeps its rectangle when the window shrinks, so it can end up off screen.
 * FloatingWindow offers no way to move it from outside, so the writer is reopened: the draft stays in
 * the store, `fitEmailWindow` refits the saved rectangle, and on a record page it docks again.
 */
export function keepEmailWindowOnScreen() {
  if (!emailWriterState.open || !emailWriterState.floating) return
  const box = document.querySelector('[data-email-window]')?.getBoundingClientRect()
  if (!box || (box.right <= window.innerWidth && box.bottom <= window.innerHeight)) return
  const { doctype, name } = emailWriterState
  closeEmail()
  nextTick(() => openEmail(doctype, name))
}
