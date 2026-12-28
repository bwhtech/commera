import { createRouter, createWebHistory } from 'vue-router'
import { INSIGHTS_DASHBOARDS } from './data/analytics'
import { hasInsights, isAdmin } from './data/boot'
import { customPluginEntry, firstPageRoute, firstPluginRoute } from './ia/plugins'
import { ia } from './ia/store'
import { SETTINGS_TABS } from './ia/settings'
import { attachSettingsRouter, DEFAULT_SETTINGS_TAB, failArrival, SETTINGS_ROUTE_NAME } from './ia/settingsRoute'

// Without Insights, these take the place of the dashboards on the same paths (BUILT_IN_REPORTS).
const builtInReportRoutes = [
  { path: '/analytics/sales', name: 'SalesReport', component: () => import('./pages/analytics/Revenue.vue') },
  { path: '/analytics/storefront', name: 'StorefrontReport', component: () => import('./pages/analytics/Storefront.vue') },
]

const routes = [
  { path: '/', name: 'Home', component: () => import('./pages/Home.vue') },
  // The phone's list of every page without a tab.
  { path: '/menu', name: 'Menu', component: () => import('./pages/Menu.vue') },
  { path: '/orders', name: 'Orders', component: () => import('./pages/Orders.vue') },
  { path: '/orders/:id', name: 'OrderDetail', component: () => import('./pages/OrderDetail.vue'), meta: { split: true } },
  { path: '/quotes', name: 'Quotes', component: () => import('./pages/Quotes.vue') },
  { path: '/quotes/:id', name: 'QuoteDetail', component: () => import('./pages/QuoteDetail.vue'), meta: { split: true } },
  { path: '/products', name: 'Products', component: () => import('./pages/Products.vue') },
  // `split`: the page owns its own scroll — a form pane and a summary pane
  // side by side, the way Helpdesk's ticket screen does it.
  { path: '/products/:id', name: 'ProductDetail', component: () => import('./pages/ProductDetail.vue'), meta: { split: true } },
  { path: '/collections', name: 'Collections', component: () => import('./pages/Collections.vue') },
  {
    path: '/collections/:id',
    name: 'CollectionDetail',
    redirect: (to) => ({ path: '/collections', query: { collection: to.params.id } }),
  },
  { path: '/attributes', name: 'Attributes', component: () => import('./pages/Attributes.vue') },
  { path: '/inventory', name: 'Inventory', component: () => import('./pages/Inventory.vue') },
  { path: '/inventory/adjustments', name: 'Adjustments', component: () => import('./pages/Adjustments.vue') },
  { path: '/pricing', name: 'Pricing', component: () => import('./pages/Pricing.vue') },
  { path: '/discounts', name: 'Discounts', component: () => import('./pages/Discounts.vue') },
  { path: '/discounts/new/:type', name: 'DiscountNew', component: () => import('./pages/DiscountDetail.vue'), meta: { split: true } },
  { path: '/discounts/:id', name: 'DiscountDetail', component: () => import('./pages/DiscountDetail.vue'), meta: { split: true } },
  { path: '/gift-cards', name: 'GiftCards', component: () => import('./pages/GiftCards.vue') },
  { path: '/gift-cards/:id', name: 'GiftCardDetail', component: () => import('./pages/GiftCardDetail.vue'), meta: { split: true } },
  { path: '/automations', name: 'Automations', component: () => import('./pages/Automations.vue') },
  // Single route record covers `/automations/new` and `/automations/:id` so useUnsavedGuard survives first save.
  {
    path: '/automations/:id',
    name: 'AutomationEditor',
    component: () => import('./pages/AutomationEditor.vue'),
    meta: { fullscreen: true },
  },
  { path: '/customers', name: 'Customers', component: () => import('./pages/Customers.vue') },
  { path: '/customers/:id', name: 'CustomerDetail', component: () => import('./pages/CustomerDetail.vue'), meta: { split: true } },
  { path: '/reviews', name: 'Reviews', component: () => import('./pages/Reviews.vue') },
  { path: '/reviews/:id', name: 'ReviewDetail', component: () => import('./pages/ReviewDetail.vue') },
  // Overview is the dashboard, so /analytics itself holds nothing: it opens
  // the first report.
  { path: '/analytics', redirect: '/analytics/sales' },
  { path: '/analytics/revenue', redirect: '/analytics/sales' },
  ...(hasInsights ? [] : builtInReportRoutes),
  {
    path: `/analytics/:report(${Object.keys(INSIGHTS_DASHBOARDS).join('|')})`,
    name: 'Report',
    component: () => import('./pages/analytics/InsightsDashboard.vue'),
    props: true,
  },
  { path: '/storefront/theme', name: 'StorefrontTheme', component: () => import('./pages/storefront/Themes.vue') },
  {
    path: '/storefront/theme/store/:name',
    name: 'StorefrontStoreTheme',
    component: () => import('./pages/storefront/StoreThemeDetail.vue'),
    props: true,
  },
  {
    path: '/storefront/theme/:theme/editor',
    name: 'StorefrontThemeEditor',
    component: () => import('./pages/storefront/ThemeEditorRoute.vue'),
    meta: { fullscreen: true },
  },
  { path: '/storefront/navigation', redirect: '/storefront/menus' },
  { path: '/storefront/navigation/:menu', redirect: (to) => `/storefront/menus/${to.params.menu}` },
  {
    path: '/storefront/menus',
    component: () => import('./pages/storefront/Navigation.vue'),
    meta: { split: true },
    children: [
      // No component: with no menu picked, the parent fills the space beside its list.
      { path: '', name: 'StorefrontNavigation' },
      {
        path: ':menu',
        name: 'StorefrontNavigationMenu',
        component: () => import('./pages/storefront/NavigationMenu.vue'),
        props: true,
      },
    ],
  },
  { path: '/storefront/translations', name: 'StorefrontTranslations', component: () => import('./pages/storefront/Translations.vue') },
  {
    path: '/storefront/translations/:lang/:resource',
    name: 'StorefrontTranslationEditor',
    component: () => import('./pages/storefront/TranslationEditor.vue'),
    // The editor's two panes scroll on their own, under a header that stays put.
    meta: { split: true },
  },
  { path: '/storefront/pages', name: 'StorefrontPages', component: () => import('./pages/storefront/Pages.vue') },
  // A Shop Web Page is named by its title, so this shadows a page literally titled "new" —
  // rare enough to live with, and the editor is still reachable from the list row.
  { path: '/storefront/pages/new', name: 'StorefrontPageNew', component: () => import('./pages/storefront/PageDetail.vue') },
  { path: '/storefront/pages/:name', name: 'StorefrontPageDetail', component: () => import('./pages/storefront/PageDetail.vue') },
  // No component on purpose: RouterView renders nothing for a matched record without one,
  // so the page App.vue hands it stays mounted behind the modal.
  {
    // No tab is the phone's list of sections; on a desktop it shows the default tab.
    path: '/settings/:tab?',
    name: SETTINGS_ROUTE_NAME,
    // beforeEnter, not `redirect`: a redirect function must always return a location,
    // and an unknown tab is the only case that moves.
    beforeEnter: (to) => {
      if (!to.params.tab) return true
      const known = SETTINGS_TABS.some((settingsTab) => settingsTab.value === to.params.tab)
      return known ? true : { path: `/settings/${DEFAULT_SETTINGS_TAB}`, replace: true }
    },
  },
  // Before /plugins/:app, which would take `custom` for an app.
  { path: '/plugins/custom/:plugin', redirect: (to) => customPluginEntry(to.params.plugin) },
  {
    path: '/plugins/custom/:plugin/:path(.*)*',
    name: 'CustomPluginPage',
    component: () => import('./pages/CustomPluginPage.vue'),
  },
  // Like /analytics, an app with several pages is a disclosure in the sidebar, so its own path opens the first page.
  {
    path: '/plugins/:app',
    redirect: (to) =>
      firstPageRoute(to.params.app) ?? { name: 'NotFound', params: { pathMatch: to.path.slice(1).split('/') } },
  },
  { path: '/plugins/:app/:page/:path(.*)*', name: 'PluginPage', component: () => import('./pages/PluginPage.vue') },
  { path: '/no-pages', name: 'NoPages', component: () => import('./pages/NoPages.vue') },
  // Last, so it only catches what nothing above claimed: without it an unknown path rendered the
  // shell with an empty content area, which reads as a screen that failed to load.
  { path: '/:pathMatch(.*)*', name: 'NotFound', component: () => import('./pages/NotFound.vue') },
]

export const router = createRouter({
  history: createWebHistory('/commera'),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})

// ia/settingsRoute derives the dialog's open/tab state from the URL, and needs the
// instance to push and to remember the page the dialog was opened over.
attachSettingsRouter(router)

// The installed app always launches at its manifest start_url, so resume the page that was open last.
router.beforeEach((to) => {
  if (to.query.source !== 'installed-app') return true
  const lastPage = ia.lastPage ? router.resolve(ia.lastPage) : null
  if (!lastPage || lastPage.name === 'NotFound') return { path: '/', replace: true }
  return { path: lastPage.path, query: lastPage.query, hash: lastPage.hash, replace: true }
})

router.beforeEach((to) => {
  if (isAdmin || to.name === 'Menu' || to.name === SETTINGS_ROUTE_NAME || to.path.startsWith('/plugins/')) return true
  const target = firstPluginRoute() ?? '/no-pages'
  return to.path === target ? true : { path: target, replace: true }
})

// A rebuild renames every lazy chunk, so a tab opened before it fails to import the next screen it has not loaded yet.
// A full load fetches the new chunk names; the remembered target stops a chunk that is really gone from reloading forever.
const STALE_CHUNK = /dynamically imported module|Importing a module script failed|Unable to preload CSS/
const STALE_CHUNK_RELOAD = 'commera:stale-chunk-reload'

router.onError((error, to) => {
  if (STALE_CHUNK.test(error?.message) && sessionStorage.getItem(STALE_CHUNK_RELOAD) !== to.fullPath) {
    sessionStorage.setItem(STALE_CHUNK_RELOAD, to.fullPath)
    window.location.assign(router.resolve(to.fullPath).href)
    return
  }
  failArrival()
})

router.afterEach((to, _from, failure) => {
  if (failure) return
  sessionStorage.removeItem(STALE_CHUNK_RELOAD)
  ia.lastPage = to.fullPath
})
