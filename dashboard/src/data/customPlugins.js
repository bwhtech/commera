import { computed, watch } from 'vue'
import { useDocumentVisibility, useTimeoutFn } from '@vueuse/core'
import { createAdminCaller } from './adminCaller'
import { createQueuedReload, useAdminRead } from './api'
import { isCustomSidebarStale } from '../ia/plugins'

const BUILD_POLL_MS = 3000

export const customPluginActions = createAdminCaller('custom_plugins.')

/** The custom plugins of Settings › Plugins, kept fresh while `isActive()` is true. */
export function useCustomPlugins(isActive) {
  const request = useAdminRead('custom_plugins.get_custom_plugins', { immediate: false })
  const reload = createQueuedReload(request)
  const plugins = computed(() => request.data?.plugins ?? [])
  const isSidebarStale = computed(() => Boolean(request.data) && isCustomSidebarStale(request.data.sidebar))

  // Publishing happens in Studio's own tab, so coming back to this one reads the states again.
  const visibility = useDocumentVisibility()
  watch(
    () => isActive() && visibility.value === 'visible',
    (isShown) => isShown && reload(),
    { immediate: true },
  )

  // Each answer starts the next wait, so a failed read stops the polling instead of toasting forever.
  const poll = useTimeoutFn(() => isActive() && reload(), BUILD_POLL_MS, { immediate: false })
  watch(
    () => request.data,
    () => plugins.value.some((plugin) => plugin.state === 'building') && poll.start(),
  )

  return { request, plugins, isSidebarStale, reload }
}
