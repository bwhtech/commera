import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { effectScope, nextTick, reactive, ref } from 'vue'
import { buildListEmptyState, createDeferredSearch, labelTabs, nextSort } from '../../src/utils/listHelpers.js'

const moduleUrl = (source) => `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`

const TABS = [
  { label: 'All', value: 'all' },
  { label: 'To ship', value: 'to_ship', counted: true },
  { label: 'Unpaid', value: 'unpaid', counted: true },
]

const EMPTY_TABS = {
  to_ship: { title: 'Nothing to ship', description: 'Orders waiting to ship show up here.' },
  unpaid: { title: 'No unpaid orders', description: 'Unpaid orders show up here.' },
}

const MESSAGES = {
  searchAll: (q) => `No orders match "${q}"`,
  searchInTab: (q, tabLabel) => `No orders match "${q}" in ${tabLabel}`,
  filters: 'No orders match these filters',
}

test('labelTabs counts only counted work queues and keeps zero only when narrowed', () => {
  assert.deepEqual(labelTabs(TABS, { all: 9, to_ship: 3, unpaid: 0 }), [
    { value: 'all', label: 'All' },
    { value: 'to_ship', label: 'To ship (3)' },
    { value: 'unpaid', label: 'Unpaid' },
  ])
  assert.equal(labelTabs(TABS, undefined)[1].label, 'To ship')
  assert.equal(labelTabs(TABS, { to_ship: 0 }, true)[1].label, 'To ship (0)')
})

test('nextSort toggles active direction and uses ascKeys instead of hardcoded column names', () => {
  assert.deepEqual(nextSort({ key: 'date', direction: 'desc' }, 'date'), { key: 'date', direction: 'asc' })
  assert.deepEqual(nextSort({ key: 'date', direction: 'asc' }, 'date'), { key: 'date', direction: 'desc' })
  assert.deepEqual(nextSort({ key: 'date', direction: 'desc' }, 'customer'), { key: 'customer', direction: 'desc' })
  assert.deepEqual(nextSort({ key: 'date', direction: 'desc' }, 'customer', { ascKeys: ['customer'] }), {
    key: 'customer',
    direction: 'asc',
  })
  assert.deepEqual(nextSort({ key: 'since', direction: 'desc' }, 'name', { ascKeys: ['name'] }), {
    key: 'name',
    direction: 'asc',
  })
})

test('empty state is not clearable when only a non-all tab narrows the list', () => {
  const empty = buildListEmptyState({
    tab: 'to_ship',
    search: '',
    filters: [],
    tabs: TABS,
    emptyTabs: EMPTY_TABS,
    messages: MESSAGES,
  })
  assert.equal(empty.isFiltered, true)
  assert.equal(empty.isSearched, false)
  assert.equal(empty.clearable, false)
  assert.equal(empty.title, 'Nothing to ship')
  assert.equal(empty.description, 'Orders waiting to ship show up here.')
})

test('empty state is clearable on search or filters, and names the active tab on tab search', () => {
  const tabSearch = buildListEmptyState({
    tab: 'to_ship',
    search: 'linen',
    filters: [],
    tabs: TABS,
    emptyTabs: EMPTY_TABS,
    messages: MESSAGES,
  })
  assert.equal(tabSearch.isSearched, true)
  assert.equal(tabSearch.isSearchOnly, true)
  assert.equal(tabSearch.clearable, true)
  assert.equal(tabSearch.clearLabel, 'Clear search')
  assert.equal(tabSearch.clearQuiet, true)
  assert.equal(tabSearch.showSearchAll, true)
  assert.equal(tabSearch.title, 'No orders match "linen" in To ship')

  const filtered = buildListEmptyState({
    tab: 'all',
    search: '',
    filters: [['grand_total', '>', 100]],
    tabs: TABS,
    emptyTabs: EMPTY_TABS,
    messages: MESSAGES,
  })
  assert.equal(filtered.isSearched, true)
  assert.equal(filtered.isSearchOnly, false)
  assert.equal(filtered.clearable, true)
  assert.equal(filtered.clearLabel, 'Clear filters')
  assert.equal(filtered.title, 'No orders match these filters')
})

test('createDeferredSearch queues edits while loading and flushes once loading settles', async () => {
  const scope = effectScope()
  const search = ref('')
  const loading = ref(false)
  const query = scope.run(() => createDeferredSearch(search, () => loading.value))

  query.value = 'a'
  await nextTick()
  assert.equal(search.value, 'a')

  loading.value = true
  await nextTick()
  query.value = 'ab'
  await nextTick()
  query.value = 'abc'
  await nextTick()
  assert.equal(search.value, 'a')

  loading.value = false
  await nextTick()
  assert.equal(search.value, 'abc')
  scope.stop()
})

async function loadUseResourceList(requestState) {
  const source = await readFile(new URL('../../src/data/useResourceList.js', import.meta.url), 'utf8')
  const vueUrl = import.meta.resolve('vue')
  globalThis.__resourceListTest = { requestState, scrolledRows: null }
  const imports = {
    vue: vueUrl,
    '@vueuse/core': moduleUrl(`
      import { watch } from '${vueUrl}'
      export const watchDebounced = (source, cb, opts) => watch(source, cb, { deep: opts?.deep })
    `),
    '@framework/ui/Filter': moduleUrl(`
      export const parseFilters = (fields, wire) => wire.map(([fieldname, operator, value]) => ({
        fieldname,
        operator,
        value,
        field: fields.find((f) => f.fieldname === fieldname),
      }))
      export const serializeFilters = (rows) => rows.map((row) => [row.fieldname, row.operator, row.value])
    `),
    './api': moduleUrl(`
      export const useAdminRead = (endpoint, opts) => {
        globalThis.__resourceListTest.readOptions = opts
        return globalThis.__resourceListTest.requestState
      }
    `),
    '../utils/useListQuery': moduleUrl(`
      import { ref } from '${vueUrl}'
      export function useListQuery(defaults) {
        globalThis.__resourceListTest.queryDefaults = defaults
        return Object.fromEntries(Object.entries(defaults).map(([k, v]) => [k, ref(structuredClone(v))]))
      }
      export function useListScroll(rows) {
        globalThis.__resourceListTest.scrolledRows = rows
      }
    `),
    '../utils/listHelpers': import.meta.resolve('../../src/utils/listHelpers.js'),
  }
  let transformed = source
  for (const [specifier, replacement] of Object.entries(imports)) {
    transformed = transformed.replaceAll(`'${specifier}'`, `'${replacement}'`)
  }
  const { useResourceList } = await import(moduleUrl(transformed))
  return useResourceList
}

test('useResourceList coordinates search queuing, clearFilters, page reset, listView invalidation, and selection pruning', async () => {
  const requestState = reactive({
    loading: false,
    data: { orders: [{ name: 'SO-1' }, { name: 'SO-2' }], total: 2, tab_counts: { to_ship: 2 } },
    reload() {},
  })
  const useResourceList = await loadUseResourceList(requestState)
  const scope = effectScope()
  const list = scope.run(() =>
    useResourceList({
      endpoint: 'orders.get_orders',
      rowsKey: 'orders',
      tabs: TABS,
      emptyTabs: EMPTY_TABS,
      emptyMessages: MESSAGES,
      defaultSort: { key: 'date', direction: 'desc' },
      ascSortKeys: ['customer'],
      filterFields: [{ fieldname: 'customer', label: 'Customer', fieldtype: 'Link' }],
      extraQuery: { stage: '' },
      params: ({ tab, search }) => ({ tab, search }),
    }),
  )

  // Selecting items and changing page invalidates listView and clears selection.
  list.selecting.value = true
  list.selection.value = ['SO-1', 'SO-2']
  const initialView = list.listView.value
  list.page.value = 2
  await nextTick()
  assert.equal(list.listView.value, initialView + 1)
  assert.deepEqual(list.selection.value, [])

  // Changing tab resets page back to 1.
  list.tab.value = 'to_ship'
  await nextTick()
  assert.equal(list.page.value, 1)
  assert.equal(list.empty.value.clearable, false)

  // Post-reload pruning removes rows that dropped off the current page.
  list.selection.value = ['SO-1', 'SO-2']
  requestState.data = { orders: [{ name: 'SO-2' }], total: 1, tab_counts: { to_ship: 1 } }
  await nextTick()
  assert.deepEqual(list.selection.value, ['SO-2'])

  // Setting search and filter conditions makes empty state clearable; clearFilters clears all three but keeps tab.
  list.query.value = 'shirt'
  list.conditions.value = [{ fieldname: 'customer', operator: '=', value: 'Ada' }]
  await nextTick()
  assert.equal(list.search.value, 'shirt')
  assert.deepEqual(list.filters.value, [['customer', '=', 'Ada']])
  assert.equal(list.empty.value.clearable, true)

  // Search-while-loading queues text until loading settles; clearFilters cancels queued text too.
  requestState.loading = true
  await nextTick()
  list.query.value = 'shirt-xl'
  await nextTick()
  assert.equal(list.search.value, 'shirt')
  list.clearFilters()
  await nextTick()
  requestState.loading = false
  await nextTick()
  assert.equal(list.search.value, '')
  assert.equal(list.query.value, '')
  assert.deepEqual(list.conditions.value, [])
  assert.deepEqual(list.filters.value, [])
  assert.equal(list.tab.value, 'to_ship')

  // Sort toggling uses ascSortKeys.
  list.toggleSort('customer')
  assert.deepEqual(list.sort.value, { key: 'customer', direction: 'asc' })
  assert.equal(list.directionFor('customer'), 'asc')
  assert.equal(list.directionFor('date'), null)

  scope.stop()
})

test('empty state honours a custom defaultTab and falls back when messages are missing', () => {
  const tabs = [
    { label: 'Active', value: 'active' },
    { label: 'Archived', value: 'archived' },
  ]
  const onDefault = buildListEmptyState({ tab: 'active', search: 'mug', filters: [], tabs, defaultTab: 'active' })
  assert.equal(onDefault.isFiltered, true)
  assert.equal(onDefault.showSearchAll, false)
  assert.equal(onDefault.clearQuiet, false)
  assert.equal(onDefault.title, 'Nothing matches “mug”')

  const tabOnly = buildListEmptyState({ tab: 'active', search: '', filters: [], tabs, defaultTab: 'active' })
  assert.equal(tabOnly.isFiltered, false)

  const otherTab = buildListEmptyState({ tab: 'archived', search: 'mug', filters: [], tabs, defaultTab: 'active', messages: {} })
  assert.equal(otherTab.showSearchAll, true)
  assert.equal(otherTab.clearQuiet, true)
  assert.equal(otherTab.title, 'Nothing matches “mug”')

  const filtered = buildListEmptyState({ tab: 'active', search: '', filters: [['x', '=', 1]], defaultTab: 'active' })
  assert.equal(filtered.title, 'Nothing matches')
  assert.equal(filtered.description, 'Try other filters.')
})

test('useResourceList without tabs or sort keeps them out of the URL and stays safe to sort', async () => {
  const requestState = reactive({ loading: false, error: null, data: { rows: [{ name: 'A' }], total: 1 }, reload() {} })
  const useResourceList = await loadUseResourceList(requestState)
  const scope = effectScope()
  const list = scope.run(() => useResourceList({ endpoint: 'x.get', rowsKey: 'rows', quiet: true }))

  const defaults = globalThis.__resourceListTest.queryDefaults
  assert.deepEqual(Object.keys(defaults).sort(), ['page', 'pageSize', 'search'])
  assert.equal(globalThis.__resourceListTest.readOptions.quiet, true)
  assert.equal(list.hasTabs.value, false)
  assert.equal(list.hasFilters.value, false)
  assert.equal(list.tab.value, 'all')
  assert.equal(list.defaultTab, 'all')
  assert.equal(list.sort.value, null)
  assert.equal(list.directionFor('name'), null)
  list.toggleSort('name')
  assert.deepEqual(list.sort.value, { key: 'name', direction: 'desc' })
  assert.deepEqual(list.tabs.value, [])
  scope.stop()
})

test('useResourceList leaves page and pageSize out of the URL when paginate is false', async () => {
  const requestState = reactive({ loading: false, error: null, data: { rows: [] }, reload() {} })
  const useResourceList = await loadUseResourceList(requestState)
  const scope = effectScope()
  scope.run(() =>
    useResourceList({
      endpoint: 'x.get',
      rowsKey: 'rows',
      tabs: TABS,
      defaultSort: { key: 'date', direction: 'desc' },
      filterFields: [{ fieldname: 'city' }],
      paginate: false,
    }),
  )
  assert.deepEqual(Object.keys(globalThis.__resourceListTest.queryDefaults).sort(), ['filters', 'search', 'sort', 'tab'])
  scope.stop()
})

test('useResourceList exposes loading, refreshing, empty and error states', async () => {
  const requestState = reactive({ loading: true, error: null, data: null, reload() {} })
  const useResourceList = await loadUseResourceList(requestState)
  const scope = effectScope()
  let reloads = 0
  requestState.reload = () => (reloads += 1)
  const list = scope.run(() => useResourceList({ endpoint: 'x.get', rowsKey: 'rows', tabs: TABS, emptyMessages: MESSAGES }))

  assert.equal(list.isInitialLoading.value, true)
  assert.equal(list.isRefreshing.value, false)
  assert.equal(list.isEmpty.value, false)

  requestState.loading = false
  requestState.data = { rows: [], total: 0 }
  assert.equal(list.isInitialLoading.value, false)
  assert.equal(list.isEmpty.value, true)

  requestState.data = { rows: [{ name: 'A' }], total: 1 }
  requestState.loading = true
  assert.equal(list.isRefreshing.value, true)
  assert.equal(list.isInitialLoading.value, false)

  requestState.loading = false
  requestState.data = null
  requestState.error = { type: 'PermissionError', message: 'Not permitted' }
  assert.equal(list.error.value.type, 'PermissionError')
  assert.equal(list.isEmpty.value, false)
  assert.equal(list.isInitialLoading.value, false)
  assert.equal(list.hasTabs.value, true)

  list.reload()
  assert.equal(reloads, 1)
  scope.stop()
})

test('useResourceList pages a fetched set on the client without refetching, and clamps the page', async () => {
  const names = Array.from({ length: 25 }, (_, index) => ({ name: `P-${index + 1}` }))
  const requestState = reactive({ loading: false, error: null, data: { rows: names }, reload() {} })
  const useResourceList = await loadUseResourceList(requestState)
  const scope = effectScope()
  const list = scope.run(() =>
    useResourceList({ endpoint: 'x.get', rowsKey: 'rows', clientSidePaging: true, params: (state) => state }),
  )

  assert.equal(list.total.value, 25)
  assert.equal(list.rows.value.length, 20)
  const sent = globalThis.__resourceListTest.readOptions.params()
  assert.equal('page' in sent, false)
  assert.equal('pageSize' in sent, false)

  list.page.value = 2
  assert.deepEqual(
    list.rows.value.map((row) => row.name),
    ['P-21', 'P-22', 'P-23', 'P-24', 'P-25'],
  )

  requestState.data = { rows: names.slice(0, 5) }
  await nextTick()
  assert.equal(list.page.value, 1)
  assert.equal(list.rows.value.length, 5)
  scope.stop()
})

test('useResourceList treats non-default extraQuery filters as filtered and resets them in clearFilters', async () => {
  const requestState = reactive({
    loading: false,
    error: null,
    data: { gift_cards: [], total: 0, tab_counts: { all: 0 } },
    reload() {},
  })
  const useResourceList = await loadUseResourceList(requestState)
  const scope = effectScope()
  const list = scope.run(() =>
    useResourceList({
      endpoint: 'gift_cards.get_gift_cards',
      rowsKey: 'gift_cards',
      tabs: TABS,
      emptyTabs: EMPTY_TABS,
      emptyMessages: { filters: 'No gift cards match' },
      extraQuery: { source: '', currency: '' },
    }),
  )

  assert.equal(list.empty.value.isFiltered, false)
  assert.equal(list.empty.value.clearable, false)

  list.source.value = 'Automation'
  await nextTick()
  assert.equal(list.empty.value.isFiltered, true)
  assert.equal(list.empty.value.isSearched, true)
  assert.equal(list.empty.value.clearable, true)
  assert.equal(list.empty.value.clearLabel, 'Clear filters')
  assert.equal(list.empty.value.title, 'No gift cards match')

  list.currency.value = 'USD'
  list.tab.value = 'to_ship'
  await nextTick()
  list.clearFilters()
  await nextTick()

  assert.equal(list.source.value, '')
  assert.equal(list.currency.value, '')
  assert.equal(list.tab.value, 'to_ship')
  assert.equal(list.empty.value.isSearched, false)
  scope.stop()
})
