import { watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

export function createRoute(path) {
  return { path, query: { new: '1' } }
}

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
