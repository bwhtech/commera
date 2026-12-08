import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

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

  for (const [key, fallback] of Object.entries(defaults)) {
    state[key] = ref(readQuery(route.query[key], fallback))
  }

  watch(
    Object.values(state),
    () => {
      const query = { ...route.query }
      for (const [key, fallback] of Object.entries(defaults)) {
        const value = writeQuery(state[key].value)
        if (value === writeQuery(fallback)) delete query[key]
        else query[key] = value
      }
      router.replace({ query })
    },
    { deep: true },
  )

  return state
}

function readQuery(raw, fallback) {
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
