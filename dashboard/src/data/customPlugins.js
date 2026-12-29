import { computed, ref, watch } from 'vue'
import { useDocumentVisibility, useSessionStorage, useTimeout, useTimeoutFn } from '@vueuse/core'
import { createAdminCaller } from './adminCaller'
import { createQueuedReload, useInlineRead, useMethodRead } from './api'
import { isCustomSidebarStale } from '../ia/plugins'

const BUILD_POLL_MS = 3000
const SLOW_BUILD_MS = 60000

export const customPluginActions = createAdminCaller('custom_plugins.')

/** The custom plugins of Settings › Plugins, kept fresh while `isActive()` is true. */
export function useCustomPlugins(isActive) {
  const request = useInlineRead('custom_plugins.get_custom_plugins')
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

/** Calls `onReady` once the site has a build of the Studio app, for a page that waits on its first one. `isSlow` turns true after a minute. */
export function useStudioBuild(studioApp, isBuilding, onReady) {
  // Kept across a reload, which would otherwise promise another short wait. 0 is no wait.
  const startedAt = useSessionStorage(`commera-build-${studioApp}`, 0)
  if (!isBuilding) {
    startedAt.value = 0
    return { isSlow: ref(false) }
  }
  startedAt.value ||= Date.now()

  const request = useMethodRead('frappe.utils.island.get_island_assets', {
    params: { name: `frappe.studio.${studioApp}` },
    immediate: false,
    quiet: true,
    onSuccess: () => {
      startedAt.value = 0
      onReady()
    },
    onError: () => poll.start(),
  })
  const poll = useTimeoutFn(() => request.reload(), BUILD_POLL_MS)
  return { isSlow: useTimeout(Math.max(0, startedAt.value + SLOW_BUILD_MS - Date.now())) }
}
