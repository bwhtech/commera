import { toValue } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { useEventListener } from '@vueuse/core'
import { confirmLeave } from './confirmLeave'

export function useUnsavedGuard({
  dirty,
  title,
  message,
  confirmLabel,
  onLeave,
  skipUpdate,
  guardUpdate = true,
}) {
  const isDirty = () => Boolean(toValue(dirty))
  const askLeave = () => (onLeave ? onLeave() : confirmLeave(title, message, confirmLabel))

  onBeforeRouteLeave(() => (onLeave ? onLeave() : isDirty() ? askLeave() : true))

  if (guardUpdate) {
    onBeforeRouteUpdate((to, from) => {
      if (!isDirty() || skipUpdate?.(to, from)) return true
      return askLeave()
    })
  }

  useEventListener(globalThis.window, 'beforeunload', (event) => {
    if (isDirty()) event.preventDefault()
  })
}
