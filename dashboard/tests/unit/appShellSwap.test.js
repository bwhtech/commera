import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { findNode, loadComponent, mount } from '../helpers/mountVue.js'
import { isFullscreenAt } from '../../src/utils/useIsMobile.js'

const shellStub = (type) => ({ render() { return Vue.h(type, this.$slots.default?.()) } })
const nothing = { render: () => null }

function renderApp({ fullscreen = false, arriving = false, failed = false, route = { meta: { fullscreen } }, mobile = false } = {}) {
  const isMobile = Vue.ref(mobile)
  const counts = { mounted: 0, unmounted: 0 }
  let firstShell = null
  const Page = {
    setup() {
      const instance = Vue.getCurrentInstance()
      Vue.onMounted(() => {
        counts.mounted++
        firstShell = shellAbove(instance.subTree.el)
      })
      Vue.onUnmounted(() => counts.unmounted++)
      return () => Vue.h('page')
    },
  }
  const App = loadComponent('App', {
    // The phone shell is lazy and <router-view> is the router's: both resolve to stubs here.
    Vue: {
      ...Vue,
      defineAsyncComponent: (loader) => (String(loader).includes('MobileLayout') ? shellStub('mobile-shell') : nothing),
      resolveComponent: (name) => (name === 'router-view' ? Page : Vue.resolveComponent(name)),
      // The test renderer's nodes have no classList for a Transition to animate.
      Transition: (props, { slots }) => slots.default?.(),
    },
    START_LOCATION: {},
    routeLocationKey: Symbol('route'),
    FrappeUIProvider: shellStub('provider'),
    moduleIcons: '',
    isAdmin: false,
    canOpenSettings: false,
    storeSetup: {},
    onboardingOpen: Vue.ref(false),
    visibleRoute: Vue.computed(() => ({ meta: {} })),
    shellRoute: Vue.computed(() => route),
    findPage: (app, page) => (app === 'tools' && page === 'counter' ? { fullscreen: 'mobile' } : undefined),
    isFullscreenAt,
    isArriving: Vue.ref(arriving),
    arrivalFailed: Vue.ref(failed),
    PageLoadError: shellStub('load-error'),
    PageHeader: shellStub('placeholder-header'),
    Spinner: shellStub('spinner'),
    useIsMobile: () => isMobile,
    useMounted: () => {
      const isMounted = Vue.ref(false)
      Vue.onMounted(() => { isMounted.value = true })
      return isMounted
    },
    AppShell: shellStub('desktop-shell'),
    AppSettingsDialog: nothing,
    SearchPalette: nothing,
    ImportDialog: nothing,
    AddProductDialog: nothing,
    AppearanceDialog: nothing,
    LanguageDialog: nothing,
    ConfirmDialog: nothing,
    PromptDialog: nothing,
    EmailComposerHost: nothing,
    emailSubject: () => '',
    closeEmailOnEscape: () => {},
    useEventListener: () => {},
    fitEmailWindow: () => {},
    keepEmailWindowOnScreen: () => {},
    useDebounceFn: (fn) => fn,
    emailWriterState: { open: false },
  })
  const { root } = mount({ render: () => Vue.h(App) })
  const shellOf = () => shellAbove(findNode(root, (node) => node.type === 'page'))
  return { root, isMobile, counts, shellOf, firstShell: () => firstShell }
}

function shellAbove(page) {
  let node = page?.parent
  while (node && !node.type.endsWith('-shell')) node = node.parent
  return node?.type
}

// The page mounts with its route already resolved, so it must render straight into the shell:
// parked and then moved, its iframes reload (the navigation and footer previews loaded twice).
test('the page mounts inside the desktop shell, not parked and moved there', async () => {
  const { firstShell } = renderApp()
  await Vue.nextTick()
  assert.equal(firstShell(), 'desktop-shell')
})

test('the page moves into the shell the viewport picks without remounting', async () => {
  const { isMobile, counts, shellOf } = renderApp()
  await Vue.nextTick()
  assert.equal(shellOf(), 'desktop-shell')

  isMobile.value = true
  await Vue.nextTick()
  await Vue.nextTick()
  assert.equal(shellOf(), 'mobile-shell')

  isMobile.value = false
  await Vue.nextTick()
  await Vue.nextTick()
  assert.equal(shellOf(), 'desktop-shell')
  assert.deepEqual(counts, { mounted: 1, unmounted: 0 })
})

// Before the first navigation lands the page's chunk is still loading: a shell page holds its header
// row, and a fullscreen page, with no shell to paint, shows a loading frame instead of a blank screen.
test('while the page loads, a shell page holds its header row', async () => {
  const { root } = renderApp({ arriving: true })
  await Vue.nextTick()
  assert.ok(findNode(root, (node) => node.type === 'placeholder-header'))
})

test('while a fullscreen page loads, it shows a loading frame', async () => {
  const { root } = renderApp({ fullscreen: true, arriving: true })
  await Vue.nextTick()
  assert.ok(findNode(root, (node) => node.type === 'spinner'))
  assert.equal(findNode(root, (node) => node.type === 'desktop-shell'), undefined)
})

// The first page's chunk would not load, even after the stale-chunk reload: say so, rather than spin forever.
test('a first page that fails to load shows the error, not a spinner', async () => {
  for (const fullscreen of [true, false]) {
    const { root } = renderApp({ fullscreen, arriving: true, failed: true })
    await Vue.nextTick()
    assert.ok(findNode(root, (node) => node.type === 'load-error'), `fullscreen: ${fullscreen}`)
    assert.equal(findNode(root, (node) => node.type === 'spinner'), undefined)
  }
})

// Plugin pages share one route, so a page asks for this in its own `plugin` block.
test("a plugin page with fullscreen: 'mobile' drops the shell on a phone only", async () => {
  const route = { name: 'PluginPage', params: { app: 'tools', page: 'counter' }, meta: {} }
  const phone = renderApp({ route, mobile: true })
  await Vue.nextTick()
  assert.equal(phone.shellOf(), undefined)
  assert.ok(findNode(phone.root, (node) => node.type === 'page'))

  const desktop = renderApp({ route })
  await Vue.nextTick()
  assert.equal(desktop.shellOf(), 'desktop-shell')
})
