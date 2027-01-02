// DOMParser makes a document that loads nothing and runs nothing, so any markup is safe to read here.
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
