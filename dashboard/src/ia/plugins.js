import { h } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import { bootValue } from '../data/boot'
import { __ } from '../data/translation'
import { runSidebarAction } from '../plugin-api/sidebar'
import { openSettings } from './settingsRoute'

// commera/www/commera.py has already filtered these for the session user, so the client only places them.
const plugins = bootValue('plugins', {}) ?? {}
const apps = plugins.apps ?? {}
const entries = plugins.entries ?? []

// An entry without `order` sorts after every ordered one, then by label, so two apps never shuffle.
function byOrder(left, right) {
  const leftOrder = left.order ?? Number.MAX_SAFE_INTEGER
  const rightOrder = right.order ?? Number.MAX_SAFE_INTEGER
  return leftOrder - rightOrder || String(left.label).localeCompare(String(right.label))
}

const DEFAULT_ICON = 'blocks'

export function iconName(icon) {
  return (icon || DEFAULT_ICON).replaceAll('-', ' ')
}

export function lucideIcon(name, fallback = DEFAULT_ICON) {
  const icon = name || fallback
  return icon.startsWith('lucide-') ? icon : `lucide-${icon}`
}

export function appTitle(app) {
  return apps[app]?.title || app
}

// A logo is an SVG URL, so it travels as a component: frappe-ui's icon props and `Icon` take either kind.
const logoIcons = new Map()

function logoIcon(iconUrl) {
  if (!logoIcons.has(iconUrl)) logoIcons.set(iconUrl, () => h(AppIcon, { src: iconUrl }))
  return logoIcons.get(iconUrl)
}

// A one-page app is that page, so the page's own icon wins; otherwise the logo, then the first page's icon.
export function appIcon(app, iconUrl = apps[app]?.icon_url) {
  const pages = appPages(app)
  if (pages.length === 1 && pages[0].icon) return lucideIcon(pages[0].icon)
  return iconUrl ? logoIcon(iconUrl) : lucideIcon(pages[0]?.icon)
}

// An entry's own icon wins; without one it wears its app's logo, then the place's generic icon.
export function pluginIcon(entry, fallback) {
  if (entry.icon) return lucideIcon(entry.icon)
  const iconUrl = apps[entry.app]?.icon_url
  return iconUrl ? logoIcon(iconUrl) : lucideIcon(null, fallback)
}

// Every app link resolves like an href against the app's root, so 'jobs/JOB-1', '../orders' and '/orders/X'
// mean the same from a page, a card and an action.
export function appLocation(app, to) {
  if (to.startsWith('/')) return to
  const resolved = new URL(to, `https://commera.invalid/plugins/${app}/`)
  return `${resolved.pathname.replace(/\/$/, '')}${resolved.search}${resolved.hash}`
}

// A page of a custom plugin can have any name, and a record name in a segment can hold a slash.
export function pluginPath(app, segments = []) {
  return ['/plugins', ...[...app.split('/'), ...segments].map(encodeURIComponent)].join('/')
}

export function pageRoute(entry) {
  return pluginPath(entry.app, entry.name.split('/').filter(Boolean))
}

export function placeEntries(place) {
  return entries.filter((entry) => entry.place === place).sort(byOrder)
}

function appPages(app) {
  return placeEntries('pages').filter((entry) => entry.app === app)
}

export function findPage(app, name) {
  return appPages(app).find((entry) => entry.name === name)
}

export function firstPageRoute(app) {
  const [first] = appPages(app)
  return first ? pageRoute(first) : null
}

// commera/plugins/custom.py keys a custom plugin as custom/<name>, a name no installed app can have.
export function findCustomPlugin(name) {
  const app = `custom/${name}`
  return apps[app] ? { ...apps[app], app } : null
}

function customPluginAddress(name) {
  return { name: 'CustomPluginPage', params: { plugin: name, path: [] } }
}

// Without a listed page, the Studio app picks its home.
export function customPluginHome(name) {
  const [first] = appPages(`custom/${name}`)
  return first?.name ? pageRoute(first) : customPluginAddress(name)
}

// The plugin's own address can be one of its pages, and a hidden page still opens by address.
export function customPluginEntry(name) {
  return findCustomPlugin(name)?.has_root_page ? customPluginAddress(name) : customPluginHome(name)
}

// `rows` are the sidebar rows of the next page load, from custom_plugins.get_custom_plugins.
export function isCustomSidebarStale(rows) {
  const signature = (list) =>
    list
      .map((row) => JSON.stringify([row.key, row.label, row.icon ?? null, row.order, row.app_title]))
      .sort()
      .join()
  const shown = placeEntries('pages')
    .filter((entry) => entry.app.startsWith('custom/'))
    .map((entry) => ({ ...entry, app_title: appTitle(entry.app) }))
  return signature(shown) !== signature(rows)
}

export function firstPluginRoute() {
  const sidebarRoute = pluginNavItems()
    .flatMap((item) => item.children ?? [item])
    .find((item) => item.to)?.to
  const [firstPage] = placeEntries('pages')
  return sidebarRoute ?? (firstPage ? pageRoute(firstPage) : null)
}

function navItem(entry) {
  return entry.place === 'sidebar'
    ? { label: entry.label, icon: pluginIcon(entry), onClick: () => runSidebarAction(entry) }
    : { label: entry.label, icon: pluginIcon(entry), to: pageRoute(entry) }
}

// One row per app: its only page or action, or a disclosure over its pages and then its actions,
// shaped like the Analytics row.
export function pluginNavItems() {
  const rows = [...placeEntries('pages').filter((entry) => entry.sidebar !== false), ...placeEntries('sidebar')]
  const byApp = new Map()
  for (const entry of rows) byApp.set(entry.app, [...(byApp.get(entry.app) ?? []), entry])
  return [...byApp.entries()]
    .map(([app, appRows]) =>
      appRows.length === 1
        ? { ...navItem(appRows[0]), icon: appRows[0].icon ? lucideIcon(appRows[0].icon) : appIcon(app) }
        : {
            label: appTitle(app),
            icon: appIcon(app),
            to: pluginPath(app),
            children: appRows.map(navItem),
          },
    )
    .sort((left, right) => left.label.localeCompare(right.label))
}

export function settingsTabValue(app) {
  return `plugin-${app}`
}

// No tab opens the plugin's own Settings tab; a Commera tab name such as 'payments' opens that one.
export function openPluginSettings(app, tab) {
  openSettings(tab ?? settingsTabValue(app))
}

export function pluginSettingsTabs() {
  return placeEntries('settings').map((entry) => ({
    value: settingsTabValue(entry.app),
    label: entry.label,
    icon: pluginIcon(entry, 'settings'),
    keywords: [appTitle(entry.app).toLowerCase(), entry.app],
    entry,
  }))
}

function appKeywords(entry) {
  return [appTitle(entry.app).toLowerCase(), entry.app, ...(entry.keywords ?? [])]
}

// Every app page is a palette destination, sidebar or not, so an app never has to declare one twice.
export function pluginPageCommands() {
  return placeEntries('pages').map((entry) => ({
    id: `ext:${entry.key}`,
    label: entry.label,
    icon: pluginIcon(entry),
    keywords: appKeywords(entry),
    suffix: entry.label === appTitle(entry.app) ? undefined : appTitle(entry.app),
    to: pageRoute(entry),
  }))
}

export function pluginCommands() {
  return placeEntries('commands').map((entry) => ({
    id: `ext:${entry.key}`,
    label: entry.label,
    icon: pluginIcon(entry, 'zap'),
    keywords: appKeywords(entry),
    appTitle: appTitle(entry.app),
    entry,
  }))
}

// All that an app ships for the dashboard, with the parts the server skipped, so every failure has a row.
export function pluginAdditions(app) {
  return [...app.entries, ...app.problems.map(skippedAddition)]
}

export function unloadedAdditions(app) {
  return pluginAdditions(app).filter((addition) => addition.error)
}

// The server words a skipped part as "order/cards/map: reason".
function skippedAddition(problem) {
  const [subject, ...reason] = problem.split(': ')
  const [name, ...place] = subject.split('/').reverse()
  const words = name.replaceAll('-', ' ')
  const label = place.length && words ? words.charAt(0).toUpperCase() + words.slice(1) : subject
  return { name, label, place: place.reverse().join('/'), error: reason.join(': ') }
}

const PLACE_LABELS = {
  pages: __('Page'),
  sidebar: __('Sidebar action'),
  'order/cards': __('Order card'),
  'product/cards': __('Product card'),
  'customer/cards': __('Customer card'),
  'order/actions': __('Order action'),
  'product/actions': __('Product action'),
  'customer/actions': __('Customer action'),
  settings: __('Settings tab'),
  commands: __('Command'),
}

export function placeLabel(place) {
  return PLACE_LABELS[place] ?? place
}
