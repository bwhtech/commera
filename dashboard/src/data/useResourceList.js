import { computed, isRef, ref, unref, watch } from 'vue'
import { watchDebounced } from '@vueuse/core'
import { parseFilters, serializeFilters } from '@framework/ui/Filter'
import { useAdminRead } from './api'
import { useListQuery, useListScroll } from '../utils/useListQuery'
import { buildListEmptyState, createDeferredSearch, labelTabs, nextSort as defaultNextSort } from '../utils/listHelpers'

export function useResourceList(options) {
  const {
    endpoint,
    rowsKey,
    rowKey = 'name',
    tabs: rawTabs = [],
    defaultTab = 'all',
    emptyTabs = {},
    emptyMessages = {},
    defaultSort = null,
    ascSortKeys = [],
    nextSort: stepSort,
    filterFields = [],
    extraQuery = {},
    params = () => ({}),
    filterDebounce = 300,
    quiet = false,
    paginate = true,
    clientSidePaging = false,
    useQuery = true,
  } = options

  // A key joins the URL only when the list uses it, so a list without tabs or sort keeps a clean query.
  const usesTabs = typeof rawTabs === 'function' || isRef(rawTabs) || Boolean(rawTabs?.length)
  const usesFilters = typeof filterFields === 'function' || isRef(filterFields) || Boolean(filterFields?.length)
  const defaults = {
    ...(usesTabs ? { tab: defaultTab } : {}),
    search: '',
    ...(defaultSort ? { sort: defaultSort } : {}),
    ...(paginate ? { page: 1, pageSize: 20 } : {}),
    ...(usesFilters ? { filters: [] } : {}),
    ...extraQuery,
  }
  const queryState = useQuery ? useListQuery(defaults) : localState(defaults)
  const tab = queryState.tab ?? ref(defaultTab)
  const search = queryState.search
  const sort = queryState.sort ?? ref(null)
  const page = queryState.page ?? ref(1)
  const pageSize = queryState.pageSize ?? ref(20)
  const filters = queryState.filters ?? ref([])
  const state = { ...queryState, tab, search, sort, page, pageSize, filters }
  const extraEntries = Object.entries(extraQuery)
  const extraRefs = extraEntries.map(([key]) => queryState[key])
  const hasActiveExtraFilters = computed(() =>
    extraEntries.some(([key, defaultValue]) => JSON.stringify(queryState[key].value) !== JSON.stringify(defaultValue)),
  )

  // Client-side paging slices one fetched set, so paging must not refetch.
  const requestKeys = Object.keys(state).filter((key) => !clientSidePaging || (key !== 'page' && key !== 'pageSize'))
  const request = useAdminRead(endpoint, {
    params: () => params(snapshotState(state, requestKeys)),
    refetch: true,
    quiet,
  })

  const availableFilters = computed(() =>
    typeof filterFields === 'function' ? filterFields(request.data) : (unref(filterFields) ?? []),
  )
  const conditions = ref(parseFilters(availableFilters.value, filters.value))
  watch(availableFilters, (next) => {
    if (!conditions.value.length) return
    conditions.value = conditions.value.map((row) => ({
      ...row,
      field: next.find((field) => field.fieldname === row.fieldname),
    }))
  })
  watchDebounced(
    conditions,
    (rows) => {
      const next = serializeFilters(rows)
      if (JSON.stringify(next) !== JSON.stringify(filters.value)) filters.value = next
    },
    { deep: true, debounce: filterDebounce },
  )

  const query = createDeferredSearch(search, () => request.loading)

  const selecting = ref(false)
  const selection = ref([])
  const listView = ref(0)

  function endSelecting() {
    selecting.value = false
    selection.value = []
  }

  // A filter, tab, or sort changes page one, so reset pagination.
  watch([search, tab, ...extraRefs, filters, sort], () => (page.value = 1), { deep: true })

  // Selections apply only to rows on screen; invalidate view and clear selection when rows change.
  watch(
    [search, tab, ...extraRefs, page, pageSize, filters, sort],
    () => {
      listView.value += 1
      selection.value = []
    },
    { deep: true },
  )

  const allRows = computed(() => request.data?.[rowsKey] ?? [])
  const total = computed(() => (clientSidePaging ? allRows.value.length : (request.data?.total ?? 0)))
  const rows = computed(() => {
    if (!clientSidePaging) return allRows.value
    const start = (page.value - 1) * pageSize.value
    return allRows.value.slice(start, start + pageSize.value)
  })

  // A smaller fetched set can leave the page past its end; step back to the last page.
  if (clientSidePaging) {
    watch([total, pageSize], () => {
      const maxPage = Math.max(1, Math.ceil(total.value / pageSize.value))
      const clamped = Math.min(Math.max(1, page.value), maxPage)
      if (clamped !== page.value) page.value = clamped
    })
  }
  if (useQuery) useListScroll(rows)

  // A reload can move a selected row off this page; keep only rows still shown.
  watch(
    () => request.data,
    (data) => {
      if (!data || !selection.value.length) return
      const shown = new Set(rows.value.map((row) => row[rowKey]))
      const kept = selection.value.filter((key) => shown.has(key))
      if (kept.length !== selection.value.length) selection.value = kept
    },
  )

  const resolvedTabs = computed(() => (typeof rawTabs === 'function' ? rawTabs(request.data) : unref(rawTabs)) ?? [])
  const empty = computed(() =>
    buildListEmptyState({
      tab: tab.value,
      search: search.value,
      filters: filters.value,
      extraFilters: hasActiveExtraFilters.value,
      tabs: resolvedTabs.value,
      emptyTabs,
      messages: emptyMessages,
      defaultTab,
    }),
  )
  const tabs = computed(() => labelTabs(resolvedTabs.value, request.data?.tab_counts, empty.value.isSearched))

  // Clearing keeps the active tab; "Search all" handles widening the tab.
  function clearFilters() {
    query.value = ''
    search.value = ''
    conditions.value = []
    filters.value = []
    for (const [key, defaultValue] of extraEntries) {
      queryState[key].value = structuredClone(defaultValue)
    }
  }

  const toggleSort = (key) => {
    const current = sort.value ?? {}
    sort.value = stepSort ? stepSort(current, key) : defaultNextSort(current, key, { ascKeys: ascSortKeys })
  }
  const directionFor = (key) => (sort.value?.key === key ? sort.value.direction : null)

  const error = computed(() => request.error)
  const isInitialLoading = computed(() => Boolean(request.loading && !rows.value.length && !request.error))
  const isRefreshing = computed(() => Boolean(request.loading && rows.value.length > 0))
  const isEmpty = computed(() => !request.loading && !request.error && !rows.value.length)
  const hasTabs = computed(() => resolvedTabs.value.length > 0)
  const hasFilters = computed(() => availableFilters.value.length > 0)
  const reload = () => request.reload()

  return {
    ...state,
    request,
    rows,
    total,
    query,
    conditions,
    availableFilters,
    tabs,
    selecting,
    selection,
    listView,
    endSelecting,
    empty,
    clearFilters,
    toggleSort,
    directionFor,
    error,
    isInitialLoading,
    isRefreshing,
    isEmpty,
    hasTabs,
    hasFilters,
    reload,
    defaultTab,
  }
}

function localState(defaults) {
  return Object.fromEntries(Object.entries(defaults).map(([key, value]) => [key, ref(structuredClone(value))]))
}

function snapshotState(state, keys) {
  return Object.fromEntries(keys.map((key) => [key, state[key].value]))
}
