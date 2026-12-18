import { computed, ref, unref, watch } from 'vue'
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
    tabs: rawTabs,
    emptyTabs = {},
    emptyMessages,
    defaultSort,
    ascSortKeys = [],
    nextSort: stepSort,
    filterFields = [],
    extraQuery = {},
    params,
    filterDebounce = 300,
  } = options

  const queryState = useListQuery({
    tab: 'all',
    search: '',
    sort: defaultSort,
    page: 1,
    pageSize: 20,
    filters: [],
    ...extraQuery,
  })
  const { tab, search, sort, page, pageSize, filters } = queryState
  const extraRefs = Object.keys(extraQuery).map((key) => queryState[key])

  const request = useAdminRead(endpoint, {
    params: () => params(snapshotState(queryState)),
    refetch: true,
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

  const total = computed(() => request.data?.total ?? 0)
  const rows = computed(() => request.data?.[rowsKey] ?? [])
  useListScroll(rows)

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

  const resolvedTabs = computed(() => (typeof rawTabs === 'function' ? rawTabs(request.data) : unref(rawTabs)))
  const empty = computed(() =>
    buildListEmptyState({
      tab: tab.value,
      search: search.value,
      filters: filters.value,
      tabs: resolvedTabs.value,
      emptyTabs,
      messages: emptyMessages,
    }),
  )
  const tabs = computed(() => labelTabs(resolvedTabs.value, request.data?.tab_counts, empty.value.isSearched))

  // Clearing keeps the active tab; "Search all" handles widening the tab.
  function clearFilters() {
    query.value = ''
    search.value = ''
    conditions.value = []
    filters.value = []
  }

  const toggleSort = (key) => {
    sort.value = stepSort ? stepSort(sort.value, key) : defaultNextSort(sort.value, key, { ascKeys: ascSortKeys })
  }
  const directionFor = (key) => (sort.value.key === key ? sort.value.direction : null)

  return {
    ...queryState,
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
  }
}

function snapshotState(state) {
  return Object.fromEntries(Object.entries(state).map(([key, refValue]) => [key, refValue.value]))
}
