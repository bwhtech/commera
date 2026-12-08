import { closeEmail, openEmail } from '@framework/ui/components/Composer'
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
 * Escape inside the email writer hides it and keeps the draft. The shared editor's own Escape
 * empties the message, which loses a half-written email. An open menu or list handles Escape first.
 */
export function closeEmailOnEscape(event) {
  if (event.key !== 'Escape' || !event.target?.closest?.('[data-email-writer]')) return
  if (document.querySelector('[role="listbox"], [role="menu"], [data-tippy-root]')) return
  event.preventDefault()
  event.stopPropagation()
  closeEmail()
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
