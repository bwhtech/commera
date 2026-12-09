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

/** Puts a list back at the row the merchant left from, once `rows` has loaded again. */
export function useListScroll(rows) {
  const path = useRoute().path
  const instance = getCurrentInstance()
  const scroller = () => findScroller(instance.vnode.el?.parentElement)

  onBeforeRouteLeave(() => {
    scrollOffsets[path] = scroller()?.scrollTop ?? 0
  })
  let restored = false
  watch(
    () => rows.value.length,
    async (length) => {
      if (!length || restored) return
      restored = true
      await nextTick()
      const scroll = scroller()
      if (scroll && scrollOffsets[path]) scroll.scrollTop = scrollOffsets[path]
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
