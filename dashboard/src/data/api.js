// Shared entry point for dashboard API reads/writes under commera.api.admin.* (useCall + toast).
import { shallowRef, watch } from 'vue'
import { toast, useCall } from 'frappe-ui'
import { errorMessage } from './errors'

// useCall expects /api/v2/method/ (v2 returns `{ data }`, v1 `{ message }` silently resolves to null).
// Client-cancelled requests (keystroke, filter, unmount) must not surface as error toasts.
export function wasAborted(error) {
  return error?.name === 'AbortError' || /aborted/i.test(error?.message ?? '')
}

const METHOD_PREFIX = '/api/v2/method/'
const ADMIN_MODULE = 'commera.api.admin.'

export const methodUrl = (path) => METHOD_PREFIX + ADMIN_MODULE + path

// GET read of any whitelisted method; pass `quiet: true` when refusals are handled inline.
export function useMethodRead(method, options = {}) {
  const { onError, quiet = false, ...rest } = options
  return useCall({
    url: METHOD_PREFIX + method,
    method: 'GET',
    onError: (error) => {
      if (wasAborted(error)) return
      if (!quiet) toast.error(errorMessage(error))
      onError?.(error)
    },
    ...rest,
  })
}

// A POST write of any whitelisted method, by its full dotted path.
export function useMethodAction(method, options = {}) {
  const { onError, quiet = false, ...rest } = options
  return useCall({
    url: METHOD_PREFIX + method,
    method: 'POST',
    immediate: false,
    onError: (error) => {
      if (wasAborted(error)) return
      if (!quiet) toast.error(errorMessage(error))
      onError?.(error)
    },
    ...rest,
  })
}

// A GET read. Every list/detail screen fetches the same way, and a failure
// surfaces the same way — as a toast, not a silently empty screen.
export function useAdminRead(path, options = {}) {
  return useMethodRead(ADMIN_MODULE + path, options)
}

// A POST write. `immediate` defaults to false — a write fires on `.submit()`,
// never on mount — and a failure toasts here so no screen has to remember to.
export function useAdminAction(path, options = {}) {
  return useMethodAction(ADMIN_MODULE + path, options)
}

// One key per opened form, sent with a POST that books a document: a retry of a request the
// server already committed gets its first result back instead of a second booking.
export function newRequestKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

export function toastUnlessDuplicate(error) {
  if (error?.type !== 'DuplicateEntryError') toast.error(errorMessage(error))
}

// For a read whose first failure shows inline: only a later one toasts, because old data still fills the screen.
export function useInlineRead(path, options = {}) {
  const request = useAdminRead(path, {
    immediate: false,
    quiet: true,
    onError: (error) => request.data && toast.error(errorMessage(error)),
    ...options,
  })
  return request
}

// A retry clears request.error at once. This keeps it until the retry ends, so its notice does not flicker.
export function useSettledError(request) {
  const settled = shallowRef(null)
  watch(
    () => [request.error, request.loading],
    ([error, loading]) => (error || !loading) && (settled.value = error),
    { immediate: true },
  )
  return settled
}

export async function trySubmit(action, params) {
  try {
    await action.submit(params)
    return true
  } catch {
    return false
  }
}

// A second reload while one is in flight aborts the first; queue one follow-up after loading settles.
export function createQueuedReload(request) {
  let queued = false
  watch(
    () => request.loading,
    (loading) => {
      if (loading || !queued) return
      queued = false
      request.reload()
    },
  )
  return function reload() {
    if (request.loading) {
      queued = true
      return
    }
    request.reload()
  }
}
