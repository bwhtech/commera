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

// `defaultTab` is the unnarrowed tab; any other tab counts as a filter. Missing messages fall back to generic copy.
export function buildListEmptyState({
  tab,
  search,
  filters,
  extraFilters = false,
  tabs = [],
  emptyTabs = {},
  messages = {},
  defaultTab = 'all',
}) {
  const hasSearch = Boolean(search)
  const hasFilters = Boolean(filters?.length) || Boolean(extraFilters)
  const isSearched = hasSearch || hasFilters
  const onDefaultTab = !tab || tab === defaultTab
  const isFiltered = isSearched || !onDefaultTab
  const isSearchOnly = hasSearch && !hasFilters
  const base = {
    isSearched,
    isFiltered,
    isSearchOnly,
    clearable: isSearched,
    clearLabel: isSearchOnly ? __('Clear search') : __('Clear filters'),
    clearQuiet: isSearchOnly && !onDefaultTab,
    showSearchAll: isSearchOnly && !onDefaultTab,
  }

  if (!isSearched) {
    const emptyTab = emptyTabs?.[tab] ?? {}
    return { ...base, title: emptyTab.title ?? '', description: emptyTab.description ?? '' }
  }

  if (isSearchOnly) {
    const tabLabel = (tabs ?? []).find((entry) => entry.value === tab)?.label
    return {
      ...base,
      title: searchTitle(messages, search, tabLabel, onDefaultTab),
      description: __('Try another search.'),
    }
  }

  return {
    ...base,
    title: messages?.filters ?? __('Nothing matches'),
    description: hasSearch ? __('Try another search, or change the filters.') : __('Try other filters.'),
  }
}

function searchTitle(messages, search, tabLabel, onDefaultTab) {
  if (!onDefaultTab && tabLabel && messages?.searchInTab) return messages.searchInTab(search, tabLabel)
  if (messages?.searchAll) return messages.searchAll(search)
  return __('Nothing matches “{0}”', [search])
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
