import { computed, shallowRef } from 'vue'
import { START_LOCATION } from 'vue-router'
import { canBuildCustomPlugins, isAdmin } from '../data/boot.js'

// Settings is a dialog *and* a URL. The route renders nothing (see router.js): the page it
// was opened over stays mounted behind it.
export const SETTINGS_ROUTE_NAME = 'Settings'

const LIMITED_DEFAULT_TAB = canBuildCustomPlugins ? 'plugins' : 'profile'
export const DEFAULT_SETTINGS_TAB = isAdmin ? 'general' : LIMITED_DEFAULT_TAB

// Handed over by router.js rather than imported: importing it back would be a cycle.
let router = null
// The location the app was opened at, resolved without loading its page.
let arrivingRoute = null

// The first navigation failed (its chunk would not load), so isArriving does not clear on its own.
const arrivalError = shallowRef(false)

// The last location that was not the dialog; null when the URL was pasted cold.
const backgroundRoute = shallowRef(null)

export function attachSettingsRouter(instance) {
  router = instance
  arrivingRoute = router.resolve(router.options.history.location)
  router.afterEach((to) => {
    if (to.name !== SETTINGS_ROUTE_NAME) backgroundRoute.value = to
  })
}

function pickedTab() {
  const location = router.currentRoute.value
  return (location.name === SETTINGS_ROUTE_NAME && location.params.tab) || ''
}

function currentTab() {
  return pickedTab() || DEFAULT_SETTINGS_TAB
}

// Plain getters, not `reactive()`: they read router.currentRoute, which is a ref, so anything
// touching them tracks the navigation itself.
export const settings = {
  get open() {
    return router.currentRoute.value.name === SETTINGS_ROUTE_NAME
  },
  set open(shouldBeOpen) {
    if (shouldBeOpen === settings.open) return
    if (shouldBeOpen) openSettings(currentTab())
    else closeSettings()
  },
  get tab() {
    return currentTab()
  },
  get pickedTab() {
    return pickedTab()
  },
  set tab(tab) {
    // reka-ui's TabsRoot writes this model back as it mounts, which without the open guard
    // would navigate to /settings/general over a cold link to /settings/payments.
    if (!settings.open || tab === pickedTab()) return
    // replace, not push: Back closes the dialog rather than stepping back through tabs.
    router.replace({ name: SETTINGS_ROUTE_NAME, params: { tab } })
  },
}

// What the shell and the page behind the dialog must keep seeing, rather than /settings/*.
export const visibleRoute = computed(() =>
  settings.open && backgroundRoute.value ? backgroundRoute.value : router.currentRoute.value,
)

// True until the first navigation lands, which waits for the page's chunk. Meanwhile currentRoute is
// START_LOCATION (`/`), so a shell drawn for it lit Home, then jumped to the real page.
export const isArriving = computed(() => router.currentRoute.value === START_LOCATION)

// Called by the router's error handler when it is not reloading: a later navigation's failure keeps its page.
export function failArrival() {
  if (isArriving.value) arrivalError.value = true
}

// Cleared by any navigation that lands, such as a sidebar link clicked past the error.
export const arrivalFailed = computed(() => arrivalError.value && isArriving.value)

// What the shell draws for: the page being opened, before its chunk has loaded.
export const shellRoute = computed(() => (isArriving.value ? arrivingRoute : visibleRoute.value))

// An unknown tab is normalised by the route record's beforeEnter.
export function openSettings(tab) {
  router.push({ name: SETTINGS_ROUTE_NAME, params: { tab } })
}

// push, not back(): a cold-opened link has no history inside the app.
export function closeSettings() {
  router.push(backgroundRoute.value?.fullPath ?? '/')
}
