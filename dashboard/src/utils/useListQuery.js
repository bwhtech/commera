import { getCurrentInstance, nextTick, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'

/**
 * A list's view state (tab, search, sort, page, filters) kept in the URL query, so going back to the
 * list or reloading it returns the merchant to the rows they were working through.
 * `defaults` names each key and its default; a value equal to its default stays out of the URL.
 * Objects and arrays are stored as JSON.
 */
export function useListQuery(defaults) {
  const route = useRoute()
  const router = useRouter()
  const state = {}
  const path = route.path
  lastQueries[path] = { ...route.query }

  for (const [key, fallback] of Object.entries(defaults)) {
    state[key] = ref(readQuery(route.query[key], fallback))
  }

  watch(
    Object.values(state),
    () => {
      lastQueries[path] = buildQuery(state, defaults, route.query)
      router.replace({ query: lastQueries[path] })
    },
    { deep: true },
  )

  return state
}

// Each list's last view, so a detail page's breadcrumb returns to the rows the merchant came from.
const lastQueries = {}

/** The way back to a list as the merchant last left it. */
export function listRoute(path) {
  return { path, query: lastQueries[path] ?? {} }
}

/** The route query with each key set to its state, and keys at their default left out. */
export function buildQuery(state, defaults, current) {
  const query = { ...current }
  for (const [key, fallback] of Object.entries(defaults)) {
    const value = writeQuery(state[key].value)
    if (value === writeQuery(fallback)) delete query[key]
    else query[key] = value
  }
  return query
}

export function readQuery(raw, fallback) {
  if (raw === undefined || raw === null) return structuredClone(fallback)
  if (typeof fallback === 'number') return Number(raw) || fallback
  if (typeof fallback === 'string') return String(raw)
  try {
    return JSON.parse(raw)
  } catch {
    return structuredClone(fallback)
  }
}

function writeQuery(value) {
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

// Each list's scroll offset when the merchant opened a record from it.
const scrollOffsets = {}
let queue = []

export function orderNeighbours(name) {
  const index = queue.indexOf(name)
  return index < 0 ? {} : { previous: queue[index - 1], next: queue[index + 1] }
}

/** Puts a list back at the row the merchant left from, once `rows` has loaded again. */
export function useListScroll(rows) {
  const route = useRoute()
  const path = route.path
  const instance = getCurrentInstance()
  const router = useRouter()
  const scroller = () => findScroller(instance.vnode.el?.parentElement)

  onBeforeRouteLeave((to) => {
    const links = [...document.querySelectorAll('a[data-slot="list-row"]')]
    const index = links.findIndex((link) => link.href === new URL(router.resolve(to.fullPath).href, location.href).href)
    if (path === '/orders') queue = index < 0 ? [] : rows.value.map((row) => row.name)
    scrollOffsets[path] = { top: scroller()?.scrollTop ?? 0, index, href: links[index]?.href, query: route.fullPath }
  })
  let restored = false
  watch(
    () => rows.value.length,
    async (length) => {
      if (!length || restored) return
      restored = true
      await nextTick()
      const scroll = scroller()
      const saved = scrollOffsets[path]
      if (!saved || saved.query !== route.fullPath) return
      if (scroll) scroll.scrollTop = saved.top
      if (saved.index < 0 || document.activeElement !== document.body) return
      const links = [...document.querySelectorAll('a[data-slot="list-row"]')]
      const target = links.find((link) => link.href === saved.href) ?? links[Math.min(saved.index, links.length - 1)]
      target?.focus({ preventScroll: true })
      target?.scrollIntoView({ block: 'nearest' })
    },
    { immediate: true },
  )
}

function findScroller(element) {
  for (let node = element; node; node = node.parentElement) {
    if (/(auto|scroll)/.test(getComputedStyle(node).overflowY)) return node
  }
  return null
}
