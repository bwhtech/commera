import { watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

export function createRoute(path) {
  return { path, query: { new: '1' } }
}

// A list page opens its own create dialog when it is reached through createRoute, so a link
// elsewhere (the search palette) reuses the page's flow instead of building another form.
export function useCreateQuery(open) {
  const route = useRoute()
  const router = useRouter()
  watch(
    () => route.query.new,
    async (value) => {
      if (!value) return
      const { new: _, ...query } = route.query
      await router.replace({ query })
      open()
    },
    { immediate: true },
  )
}
