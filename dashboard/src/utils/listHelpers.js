import { ref, watch } from 'vue'
import { __ } from '../data/translation.js'

// Work queues show their size once counted; keep zero under search/filter so tabs do not shift.
export function labelTabs(tabs, counts, keepZero = false) {
  return tabs.map(({ label, value, counted }) => {
    const count = counts?.[value]
    const shown = counted && (count || (keepZero && count === 0))
    return { value, label: shown ? `${label} (${count})` : label }
  })
}

export function nextSort(current, key, { ascKeys = [] } = {}) {
  if (current.key === key) return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' }
  return { key, direction: ascKeys.includes(key) ? 'asc' : 'desc' }
}

export function buildListEmptyState({ tab, search, filters, tabs, emptyTabs = {}, messages }) {
  const hasSearch = Boolean(search)
  const hasFilters = Boolean(filters?.length)
  const isSearched = hasSearch || hasFilters
  const isFiltered = isSearched || tab !== 'all'
  const isSearchOnly = hasSearch && !hasFilters
  const base = {
    isSearched,
    isFiltered,
    isSearchOnly,
    clearable: isSearched,
    clearLabel: isSearchOnly ? __('Clear search') : __('Clear filters'),
    clearQuiet: isSearchOnly && tab !== 'all',
    showSearchAll: isSearchOnly && tab !== 'all',
  }

  if (!isSearched) {
    const emptyTab = emptyTabs[tab] ?? {}
    return { ...base, title: emptyTab.title ?? '', description: emptyTab.description ?? '' }
  }

  if (isSearchOnly) {
    const tabLabel = tabs.find((entry) => entry.value === tab)?.label
    return {
      ...base,
      title: tab === 'all' ? messages.searchAll(search) : messages.searchInTab(search, tabLabel),
      description: __('Try another search.'),
    }
  }

  return {
    ...base,
    title: messages.filters,
    description: hasSearch ? __('Try another search, or change the filters.') : __('Try other filters.'),
  }
}

// A search sent while the list is still loading aborts that read; hold the latest text until it settles.
export function createDeferredSearch(search, isLoading) {
  const query = ref(search.value)
  watch(search, (value) => {
    query.value = value
  })
  watch(query, (value) => {
    if (!isLoading()) search.value = value
  })
  watch(isLoading, (loading) => {
    if (!loading) search.value = query.value
  })
  return query
}
