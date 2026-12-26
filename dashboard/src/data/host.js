// Host boot injected by commera_dashboard_boot when mounted behind a Control plane.
// Empty on stock sites, so every helper falls back to single-origin behavior.
const rawHost = () => {
  const host = globalThis.__commera_host ?? globalThis.host
  return host && typeof host === 'object' ? host : {}
}

export const hostBoot = rawHost()
export const hostMount = typeof hostBoot.mount === 'string' ? hostBoot.mount.replace(/\/+$/, '') : ''
export const isMounted = Boolean(hostMount)
export const isIsolated = isMounted || Boolean(hostBoot.isolate || globalThis.is_isolated)
export const storesUrl = typeof hostBoot.stores_url === 'string' && hostBoot.stores_url ? hostBoot.stores_url : null

export function dashboardBase() {
  return hostMount ? `${hostMount}/commera` : '/commera'
}

export function liveOrigin() {
  if (isMounted && typeof hostBoot.live_origin === 'string' && hostBoot.live_origin) {
    return hostBoot.live_origin.replace(/\/+$/, '')
  }
  return typeof window !== 'undefined' ? window.location.origin : ''
}

export function liveHost() {
  try {
    return new URL(liveOrigin()).host
  } catch {
    return typeof window !== 'undefined' ? window.location.host : ''
  }
}

export function storefrontHref(path = '/') {
  const origin = liveOrigin()
  if (!origin) return path
  return new URL(path, `${origin}/`).href
}

export function mountedUrl(path) {
  if (!hostMount || !path || !path.startsWith('/')) return path
  if (path === hostMount || path.startsWith(`${hostMount}/`)) return path
  return `${hostMount}${path}`
}

export function logoutRedirectUrl() {
  if (isMounted && typeof hostBoot.logout_url === 'string' && hostBoot.logout_url) {
    return hostBoot.logout_url
  }
  return '/login'
}
