import { h } from 'vue'

const MESSAGE_TYPES = ['success', 'error', 'warning', 'info', 'message', 'loading']

// frappe-ui reads a string as HTML, and a render function as it is.
export function plainText(text) {
  return () => h('span', text)
}

// Toasts name products, customers, and files, so each message shows as the text it is. Changing the
// shared object once covers every screen and every plugin that is given it.
export function showToastsAsText(toast) {
  for (const type of MESSAGE_TYPES) {
    const show = toast[type]
    toast[type] = (message, options) => show(toPlainText(message), withPlainDescription(options))
  }
}

function toPlainText(message) {
  return typeof message === 'string' ? plainText(message) : message
}

function withPlainDescription(options) {
  return options?.description ? { ...options, description: toPlainText(options.description) } : options
}
