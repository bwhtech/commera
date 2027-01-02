// A link that comes from outside the store, such as a carrier's, when it opens a web page or a path on
// this site. Anything else, such as a javascript: link, gives null.
export function webUrl(url) {
  if (!url) return null
  try {
    return ['http:', 'https:'].includes(new URL(url, 'https://store.invalid').protocol) ? url : null
  } catch {
    return null
  }
}
