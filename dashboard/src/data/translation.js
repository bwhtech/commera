import { bootValue } from './boot.js'

// Filled by loadTranslations() before the app modules load, because their module-level labels call `__()`.
const messages = {}

// Frappe's `__(text, replacements, context)`: a string keyed `text:context` wins over the bare `text`,
// and an untranslated string falls back to the English source, so a missing entry never blanks a label.
export function createTranslator(translations, english = {}) {
  return function __(text, replacements, context) {
    if (typeof text !== 'string' || !text) return text
    const source = english[text] ?? text
    const translated = (context && translations[`${source}:${context}`]) || translations[source] || source
    return formatMessage(translated, replacements)
  }
}

// English wording the shared Frappe components (@framework/ui) ship, as this dashboard says it.
const ENGLISH = {
  'Hi John, \n\nCan you please provide more details on this...': 'Write your message…',
}

export const __ = createTranslator(messages, ENGLISH)

export async function loadTranslations(fetchMessages = fetch) {
  const params = new URLSearchParams({ v: bootValue('translations_version', ''), lang: bootValue('lang', 'en') })
  try {
    const response = await fetchMessages(`/api/method/commera.localization.boot_translations.get_boot_translations?${params}`, {
      credentials: 'same-origin',
    })
    Object.assign(messages, (await response.json()).message || {})
  } catch {
    // An unreachable dictionary leaves the shell in English rather than blank.
  }
}

// Templates reach `__` as a global property, the way Desk templates call `__()` with no import.
export const translation = {
  install(app) {
    app.config.globalProperties.__ = __
  },
}

// Arrays and numeric-keyed objects both fill `{0}`, as in Desk and the plugin kit before it.
function formatMessage(text, replacements) {
  if (!replacements || typeof replacements !== 'object') return text
  return text.replace(/\{(\d+)\}/g, (placeholder, index) => replacements[index] ?? placeholder)
}
