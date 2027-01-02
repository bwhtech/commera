import { __ } from './translation.js'

// What Chrome, Firefox, and Safari say when a request never got an answer.
const NO_ANSWER = /^(TypeError: )?(Failed to fetch|Load failed|NetworkError when attempting to fetch resource\.?)$/
const PROXY_FAILURE = /^(Bad Gateway|Service Unavailable|Gateway Timeout|Internal Server Error|Request Entity Too Large|Too Many Requests)$/i
const HTML_ENTITIES = {
  '&amp;': '&',
  '&lt;': '<',
  '&gt;': '>',
  '&quot;': '"',
  '&#39;': "'",
  '&apos;': "'",
  '&nbsp;': ' ',
}

export const isConnectionError = (error) => NO_ANSWER.test(error?.message?.trim() ?? '')

function decodeEntities(text) {
  return text.replace(/&(amp|lt|gt|quot|#39|apos|nbsp);/g, (entity) => HTML_ENTITIES[entity] ?? entity)
}

function cleanRawMessage(raw) {
  if (!raw) return ''
  return decodeEntities(
    String(raw)
      .replace(/<br\s*\/?>/gi, '\n')
      .replace(/<[^>]+>/g, '')
      .replace(/^\s*[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning):\s*/, '')
      .replace(/^\s*(?:Forbidden|NotFound|SessionStopped|UnsupportedMediaType):\s*/, ''),
  ).trim()
}

// Frappe prefixes every thrown message with its exception class, which is for
// a traceback, not for a shop owner.
export function errorMessage(error, fallback = __('Could not complete this request. Try again.')) {
  if (isConnectionError(error)) return __('Could not reach the store. Check your connection, then try again.')

  const type = error?.type ?? ''
  if (['CSRFTokenError', 'AuthenticationError', 'SessionStopped'].includes(type) || error?.status === 401) {
    return __('Your session expired. Sign in again to continue.')
  }
  if (error?.status === 413) {
    return __('This file is too large to upload. Choose a smaller file and try again.')
  }
  if (error?.status === 429) {
    return __('Too many requests. Wait a moment and try again.')
  }
  if (error?.status >= 502 && error?.status <= 504) {
    return __('The store server is temporarily busy. Try again in a moment.')
  }

  const raw = error?.messages?.[0] || error?.message
  const message = cleanRawMessage(raw)
  // An unexpected server failure arrives as "ConnectionError (Traceback)": the class name of a crash,
  // which tells a shop owner nothing. The fallback says it plainly; the traceback stays in the logs.
  if (!message || /\(Traceback\)\s*$/.test(message) || PROXY_FAILURE.test(message)) {
    if (type === 'TimestampMismatchError') {
      return __('This record was changed elsewhere. Reload to get the latest version before saving.')
    }
    return fallback
  }
  if ((type === 'PermissionError' || type === 'Forbidden') && /^not permitted\.?$/i.test(message)) {
    return __('You do not have permission to do this. Ask a site admin for access.')
  }
  return message
}

export function uploadErrorMessage(error) {
  if (error?.kind === 'abort') return ''
  return errorMessage(error, __('Check the file size and format, then try again.'))
}

// The server refuses a save made over changes the screen never loaded with Frappe's
// TimestampMismatchError, so the screen reloads instead of retrying the same stale state.
export function isStaleWrite(error) {
  return error?.type === 'TimestampMismatchError' || /^\s*TimestampMismatchError\b/.test(error?.message ?? '')
}
