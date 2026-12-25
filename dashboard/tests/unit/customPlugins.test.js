import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadPluginNav } from '../helpers/loadPluginNav.js'

function page(name, label, order, app = 'custom/returns-desk') {
  return { key: `${app}:pages:${name}`, app, place: 'pages', name, label, icon: 'repeat', order }
}

const returnsDesk = { title: 'Returns desk', studio_app: 'returns-desk', state: 'live', studio_url: null }

test('a custom plugin with several pages is one row that expands to them, in server order', async () => {
  const { pluginNavItems } = await loadPluginNav({
    apps: { 'custom/returns-desk': returnsDesk },
    entries: [page('returns', 'Returns', 0), page('exchanges', 'Exchanges', 1), page('reports/weekly', 'A weekly report', 2)],
  })

  const [row, ...others] = pluginNavItems()

  assert.equal(others.length, 0)
  assert.deepEqual([row.label, row.icon, row.to], ['Returns desk', 'lucide-repeat', '/plugins/custom/returns-desk'])
  assert.deepEqual(
    row.children.map((child) => [child.label, child.to]),
    [
      ['Returns', '/plugins/custom/returns-desk/returns'],
      ['Exchanges', '/plugins/custom/returns-desk/exchanges'],
      ['A weekly report', '/plugins/custom/returns-desk/reports/weekly'],
    ],
  )
})

test('a custom plugin with one page is a plain row', async () => {
  const { pluginNavItems } = await loadPluginNav({
    apps: { 'custom/returns-desk': returnsDesk },
    entries: [page('home', 'Returns desk', 0)],
  })

  const [row] = pluginNavItems()

  assert.equal(row.children, undefined)
  assert.deepEqual([row.label, row.to], ['Returns desk', '/plugins/custom/returns-desk/home'])
})

test('custom plugins and app plugins share the section, sorted by label', async () => {
  const { pluginNavItems } = await loadPluginNav({
    apps: { 'custom/returns-desk': returnsDesk, printer: { title: 'Printer' } },
    entries: [page('jobs', 'Print jobs', null, 'printer'), page('home', 'Returns desk', 0)],
  })
  assert.deepEqual(pluginNavItems().map((row) => row.to), ['/plugins/printer/jobs', '/plugins/custom/returns-desk/home'])
})

test('the search palette lists each page under the name of its plugin', async () => {
  const { pluginPageCommands } = await loadPluginNav({
    apps: { 'custom/returns-desk': returnsDesk, 'custom/size-guide': { ...returnsDesk, title: 'Size guide' } },
    entries: [page('returns', 'Returns', 0), page('sizes', 'Size guide', 0, 'custom/size-guide')],
  })
  assert.deepEqual(
    pluginPageCommands().map(({ label, suffix, to }) => [label, suffix, to]),
    [
      ['Returns', 'Returns desk', '/plugins/custom/returns-desk/returns'],
      ['Size guide', undefined, '/plugins/custom/size-guide/sizes'],
    ],
  )
})

test('a custom plugin resolves by its name, and one that is not in the boot does not', async () => {
  const { findCustomPlugin } = await loadPluginNav({ apps: { 'custom/returns-desk': returnsDesk }, entries: [] })
  assert.deepEqual(findCustomPlugin('returns-desk'), { ...returnsDesk, app: 'custom/returns-desk' })
  assert.equal(findCustomPlugin('size-guide'), null)
})

test('an address encodes each segment, so a record name with a slash stays one segment', async () => {
  const { pluginPath } = await loadPluginNav({})
  assert.equal(pluginPath('custom/returns-desk', ['returns', 'RT/2026/7']), '/plugins/custom/returns-desk/returns/RT%2F2026%2F7')
  assert.equal(pluginPath('custom/مقاسات'), `/plugins/custom/${encodeURIComponent('مقاسات')}`)
})

const ownAddress = { name: 'CustomPluginPage', params: { plugin: 'returns-desk', path: [] } }

test("a plugin's own address opens its first page, unless a page has that address itself", async () => {
  const load = (entries, has_root_page = false) =>
    loadPluginNav({ apps: { 'custom/returns-desk': { ...returnsDesk, has_root_page } }, entries })

  const listed = await load([page('returns', 'Returns', 0)])
  assert.equal(listed.customPluginEntry('returns-desk'), '/plugins/custom/returns-desk/returns')

  for (const nav of [await load([]), await load([page('', 'Home', 0)], true), await load([page('home', 'Home', 0)], true)])
    assert.deepEqual(nav.customPluginEntry('returns-desk'), ownAddress)
})

test('opening a plugin goes to its first listed page, even when a hidden page has its own address', async () => {
  const apps = { 'custom/returns-desk': { ...returnsDesk, has_root_page: true } }
  const hidden = await loadPluginNav({ apps, entries: [page('home', 'Home', 0)] })
  assert.equal(hidden.customPluginHome('returns-desk'), '/plugins/custom/returns-desk/home')
  const listed = await loadPluginNav({ apps, entries: [page('', 'Overview', 0), page('home', 'Home', 1)] })
  assert.deepEqual(listed.customPluginHome('returns-desk'), ownAddress)
})

test('a plugin without an icon goes by the name of the icon it shows', async () => {
  const { iconName, lucideIcon } = await loadPluginNav({})
  assert.deepEqual([iconName(null), lucideIcon(null)], ['blocks', 'lucide-blocks'])
  assert.equal(iconName('shopping-bag'), 'shopping bag')
})

test('a part the server skipped is an addition that did not load, so the count matches the rows', async () => {
  const { pluginAdditions, unloadedAdditions } = await loadPluginNav({ apps: {}, entries: [] })
  const app = {
    entries: [
      { name: 'tracking', label: 'Tracking', place: 'order/cards' },
      { name: 'label', label: 'Print label', place: 'order/actions', error: 'Not built.' },
    ],
    problems: ['order/cards/stock-map: Reason: it has no module.', "manifest.json: isn't valid."],
  }

  assert.equal(pluginAdditions(app).length, 4)
  assert.deepEqual(
    unloadedAdditions(app).map(({ label, place, error }) => [label, place, error]),
    [
      ['Print label', 'order/actions', 'Not built.'],
      ['Stock map', 'order/cards', 'Reason: it has no module.'],
      ['manifest.json', '', "isn't valid."],
    ],
  )
})
