import { closeEmail, openEmail } from '@framework/ui/components/Composer'
import { storeName } from './boot'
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
