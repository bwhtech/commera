import { effectScope } from 'vue'
import { createAdminCaller } from './adminCaller'
import { useAdminAction } from './api'
import { language, storeName } from './boot'
import { longDate, shortDate } from './format'
import { __ } from './translation'

const { attempt, call } = createAdminCaller('pages.')
const quietScope = effectScope(true)
const quietSaveAction = quietScope.run(() => useAdminAction('pages.save_page', { quiet: true }))

const timeOfDay = new Intl.DateTimeFormat([language, 'en'], {
  hour: 'numeric',
  minute: '2-digit',
  timeZone: 'UTC',
  numberingSystem: 'latn',
})

// Frappe returns naive site-timezone timestamps ("YYYY-MM-DD HH:MM:SS"), so comparing against
// the browser's local clock via dayjs().fromNow() drifts across timezones. Formatting the
// site's own date and clock time keeps same-day edits distinguishable without timezone skew.
export function formatPageTimestamp(iso, { withYear = false } = {}) {
  if (!iso) return '—'
  const datePart = withYear ? longDate(iso) : shortDate(iso)
  const match = String(iso).match(/[T ](\d{2}):(\d{2})/)
  if (!match) return datePart
  const timePart = timeOfDay.format(new Date(Date.UTC(2000, 0, 1, Number(match[1]), Number(match[2]))))
  return `${datePart}, ${timePart}`
}

// Exact equivalents of frappe.website.utils.CLEANUP_PATTERN_1..3 used by ShopWebPage.before_save.
const CLEANUP_DROP = /[~!@#$%^&*+()<>,."'?]/g
const CLEANUP_HYPHEN = /[:/]/g
const CLEANUP_REPEAT = /-+/g
const INVALID_SLUG_CHARS = /[\s#?\\/]|[\u0000-\u001f]/
const MEANINGFUL_MEDIA = /<(img|table|hr|iframe|video)\b/i

export function defaultPageUrlPrefix() {
  return '/page/'
}

export function defaultSeoTitleSuffix() {
  return storeName.value ? ` | ${storeName.value}` : ''
}

// Mirrors ShopWebPage.before_save (`cleanup_page_name(title).replace("_", "-")`) so the
// preview URL always matches what the server persists, including punctuation and length limits.
export function slugifyPageTitle(title) {
  const raw = String(title ?? '').trim()
  if (!raw) return ''
  return raw
    .toLowerCase()
    .replace(CLEANUP_DROP, '')
    .replace(CLEANUP_HYPHEN, '-')
    .split(/\s+/)
    .filter(Boolean)
    .join('-')
    .replace(CLEANUP_REPEAT, '-')
    .replace(/_/g, '-')
    .slice(0, 140)
}

export function validateRouteSlug(slug) {
  const cleaned = String(slug ?? '').trim()
  if (!cleaned) return ''
  if (cleaned.includes('/')) return __('Enter a single URL slug without slashes.')
  if (INVALID_SLUG_CHARS.test(cleaned)) return __('Remove spaces, #, ?, or backslashes from the URL.')
  return ''
}

export function withPeriod(text) {
  const value = String(text ?? '').trim()
  if (!value) return ''
  return /[.!?؟。]$/.test(value) ? value : `${value}.`
}

export function stripHtmlText(html) {
  const raw = String(html ?? '')
  if (!raw) return ''
  if (typeof DOMParser !== 'undefined') {
    const parsed = new DOMParser().parseFromString(raw, 'text/html')
    return (parsed.body?.textContent ?? '').replace(/\s+/g, ' ').trim()
  }
  return raw
    .replace(/<[^>]*>/g, ' ')
    .replace(/&nbsp;/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

export function isBlankRichText(html) {
  const raw = String(html ?? '')
  if (MEANINGFUL_MEDIA.test(raw)) return false
  return !stripHtmlText(raw)
}

export function isNotFoundError(error) {
  return error?.type === 'DoesNotExistError'
}

export function shareImageFilename(url) {
  const clean = String(url ?? '').split(/[?#]/)[0]
  const segment = clean.split('/').filter(Boolean).pop()
  if (!segment) return url
  try {
    return decodeURIComponent(segment)
  } catch {
    return segment
  }
}

export function absoluteStorefrontUrl(path, origin) {
  if (!path) return ''
  const base = (origin || (typeof window !== 'undefined' ? window.location.origin : '')).replace(/\/+$/, '')
  return `${base}${path.startsWith('/') ? path : `/${path}`}`
}

// Resolves to the saved page, or null when the server refused it.
export async function savePage(fields) {
  return await call('save_page', fields)
}

// Quiet save returning `{ data, error }` so the detail screen maps field errors inline without
// double-toasting, and toasts once itself for any unmapped server error.
export async function savePageResult(fields) {
  try {
    return { data: await quietSaveAction.submit(fields), error: null }
  } catch (error) {
    return { data: null, error }
  }
}

// delete_page answers with nothing, so success is read off the absence of an error.
export async function removePage(name) {
  const { error } = await attempt('delete_page', { name })
  return !error
}
