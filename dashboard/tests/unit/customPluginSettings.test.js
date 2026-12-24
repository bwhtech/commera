import assert from 'node:assert/strict'
import { test } from 'node:test'
import { pluginSummary, stateBadge, stateNotice, toggleHiddenPage } from '../../src/data/customPluginState.js'
import { loadPluginNav } from '../helpers/loadPluginNav.js'

const plugin = {
  state: 'live',
  is_island: true,
  share_with_users: false,
  hidden_pages: [],
  pages: [
    { name: 'page-1', title: 'Returns', route: '/returns' },
    { name: 'page-2', title: 'Exchanges', route: '/exchanges' },
  ],
}

test('a live or a turned-off plugin asks for nothing', () => {
  assert.equal(stateNotice(plugin), null)
  assert.equal(stateNotice({ ...plugin, state: 'off' }), null)
})

test('every state has a label, and a plugin that is not live says what to do next', () => {
  for (const state of ['live', 'draft', 'building', 'build_failed', 'off']) assert.ok(stateBadge({ state }).label)
  assert.match(stateNotice({ ...plugin, state: 'draft' }).description, /publish/)
  assert.match(stateNotice({ ...plugin, state: 'building' }).description, /updates by itself/)
})

test('a failed build names the switch only when the switch is the cause', () => {
  const failed = { ...plugin, state: 'build_failed' }
  assert.match(stateNotice(failed).description, /publish it again/)
  assert.doesNotMatch(stateNotice(failed).description, /Publish as Island/)
  assert.match(stateNotice({ ...failed, is_island: false }).description, /Publish as Island is off/)
})

test('the summary counts the pages that the sidebar lists, or the published ones while it lists none', () => {
  assert.deepEqual(pluginSummary({ ...plugin, pages: [] }), ['No published pages'])
  assert.deepEqual(pluginSummary(plugin), ['2 pages in the sidebar'])
  assert.deepEqual(pluginSummary({ ...plugin, state: 'off' }), ['2 published pages'])
  assert.deepEqual(pluginSummary({ ...plugin, hidden_pages: ['page-2', 'page-deleted'] }), ['1 page in the sidebar'])
  assert.deepEqual(pluginSummary({ ...plugin, share_with_users: true }), ['2 pages in the sidebar', 'Shared'])
  assert.deepEqual(pluginSummary({ ...plugin, share_with_users: true, state: 'build_failed' }), ['2 published pages'])
})

test('hiding a page adds its name once, and showing it removes only that name', () => {
  assert.deepEqual(toggleHiddenPage(['page-1'], 'page-2', false), ['page-1', 'page-2'])
  assert.deepEqual(toggleHiddenPage(['page-1'], 'page-1', false), ['page-1'])
  assert.deepEqual(toggleHiddenPage(['page-1', 'page-2'], 'page-1', true), ['page-2'])
})

test('the sidebar is stale only when the next page load would draw other rows', async () => {
  const row = { key: 'custom/returns-desk:pages:returns', app: 'custom/returns-desk', place: 'pages', name: 'returns', label: 'Returns', icon: 'repeat', order: 0 }
  const second = { ...row, key: 'custom/returns-desk:pages:exchanges', name: 'exchanges', label: 'Exchanges', order: 1 }
  const { isCustomSidebarStale } = await loadPluginNav({
    apps: { 'custom/returns-desk': { title: 'Returns desk' }, printer: { title: 'Printer' } },
    entries: [row, second, { key: 'printer:pages:jobs', app: 'printer', place: 'pages', name: 'jobs', label: 'Jobs' }],
  })
  const next = [second, row].map((entry) => ({ ...entry, app_title: 'Returns desk' }))

  assert.equal(isCustomSidebarStale(next), false)
  assert.equal(isCustomSidebarStale(next.slice(1)), true)
  assert.equal(isCustomSidebarStale(next.map((entry) => ({ ...entry, icon: 'coins' }))), true)
  assert.equal(isCustomSidebarStale(next.map((entry) => ({ ...entry, app_title: 'Refund desk' }))), true)
  assert.equal(isCustomSidebarStale([]), true)
})
