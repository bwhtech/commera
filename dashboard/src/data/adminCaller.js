import { computed, effectScope, ref } from 'vue'
import { useAdminAction } from './api'

// One useCall per method so concurrent calls do not abort each other; detached scope outlives callers.
export function createAdminCaller(modulePath) {
  const scope = effectScope(true)
  const requests = new Map()
  const pending = ref(0)

  function requestFor(method, quiet = false) {
    const key = quiet ? `${method}:quiet` : method
    let request = requests.get(key)
    if (!request) {
      request = scope.run(() => useAdminAction(modulePath + method, { quiet }))
      requests.set(key, request)
    }
    return request
  }

  // Both halves of the outcome: a screen that must tell a refusal from a genuinely
  // empty answer needs the error handed back, not only toasted.
  async function attempt(method, params = {}, options = {}) {
    const request = requestFor(method, Boolean(options.quiet))
    pending.value += 1
    try {
      return { data: await request.submit(params), error: null }
    } catch (error) {
      return { data: null, error }
    } finally {
      pending.value -= 1
    }
  }

  // Resolves to the endpoint's answer, or null when it refused.
  async function call(method, params = {}) {
    const { data } = await attempt(method, params)
    return data
  }

  return { attempt, call, loading: computed(() => pending.value > 0) }
}
