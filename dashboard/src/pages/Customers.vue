<script setup>
import { computed, ref, watch } from 'vue'
import { Button, ScrollArea, Tooltip } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListHeaderCellSort, ListRow, ListRows } from 'frappe-ui/list'
import { watchDebounced } from '@vueuse/core'
import { usePageQuery } from '../utils/pageWidth'
import { Filter, parseFilters, serializeFilters } from '@framework/ui/Filter'
import AppPageHeader from '../components/AppPageHeader.vue'
import StatusBadge from '../components/StatusBadge.vue'
import PageBody from '../components/PageBody.vue'
import ListTabs from '../components/ListTabs.vue'
import ListPagination from '../components/ListPagination.vue'
import ListSkeleton from '../components/ListSkeleton.vue'
import EmptyState from '../components/EmptyState.vue'
import SearchInput from '../components/SearchInput.vue'
import ListToolbar from '../components/list/ListToolbar.vue'
import ListSortButton from '../components/list/ListSortButton.vue'
import FilterChips from '../components/list/FilterChips.vue'
import { SORT_CHOICES, orderCountLine } from '../components/customer/customerView'
import { labelTabs, nextSort } from '../components/order/orderView'
import { useAdminRead } from '../data/api'
import { b2bEnabled } from '../data/boot'
import { money, shortDate, wholesaleStatus } from '../data/format'
import { __ } from '../data/translation'
import { useIsMobile } from '../utils/useIsMobile'
import { useListQuery, useListScroll } from '../utils/useListQuery'
import { ia } from '../ia/store'
import { customerRoute } from '../ia/routes'

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Repeat'), value: 'repeat' },
  { label: __('No orders yet'), value: 'no_orders', counted: true },
  { label: __('Wholesale'), value: 'b2b', wholesale: true },
  { label: __('Wholesale requests'), value: 'b2b_pending', counted: true, wholesale: true },
]

// What an empty tab says when nothing but the tab narrows the list.
const EMPTY_TABS = {
  repeat: { title: __('No repeat customers yet'), description: __('Customers with two or more paid orders show up here.') },
  no_orders: { title: __('Every customer has ordered'), description: __('Customers who have not ordered yet show up here.') },
  b2b: { title: __('No wholesale customers yet'), description: __('Approved wholesale customers show here.') },
  b2b_pending: { title: __('No wholesale requests'), description: __('New wholesale requests show here.') },
}

// Orders and Spent are figures the server works out per customer (customers.CUSTOMER_FILTER_FIELDS).
const FILTER_FIELDS = [
  { fieldname: 'city', label: __('City'), fieldtype: 'Data' },
  { fieldname: 'orders', label: __('Orders'), fieldtype: 'Int' },
  { fieldname: 'spent', label: __('Spent'), fieldtype: 'Currency' },
  { fieldname: 'creation', label: __('Customer since'), fieldtype: 'Date' },
]

const { tab, search, sort, page, pageSize, filters } = useListQuery({
  tab: 'all',
  search: '',
  sort: { key: 'since', direction: 'desc' },
  page: 1,
  pageSize: 20,
  filters: [],
})

// The URL keeps the Filter's wire rows; the control needs each row's field back to draw it.
const conditions = ref(parseFilters(FILTER_FIELDS, filters.value))
watchDebounced(
  conditions,
  (rows) => {
    const next = serializeFilters(rows)
    if (JSON.stringify(next) !== JSON.stringify(filters.value)) filters.value = next
  },
  { deep: true, debounce: 300 },
)

const customersRequest = useAdminRead('customers.get_customers', {
  params: () => ({
    tab: tab.value,
    search: search.value || undefined,
    sort_by: sort.value.key,
    sort_order: sort.value.direction,
    start: (page.value - 1) * pageSize.value,
    page_length: pageSize.value,
    conditions: filters.value.length ? JSON.stringify(filters.value) : undefined,
  }),
  refetch: true,
})

// A new search, tab, filter or sort changes what page one is, so it sends you back to it.
watch([search, tab, filters, sort], () => (page.value = 1), { deep: true })

const total = computed(() => customersRequest.data?.total ?? 0)
const rows = computed(() => customersRequest.data?.customers ?? [])
useListScroll(rows)
const availableSorts = computed(() => SORT_CHOICES.filter(({ key }) =>
  !customersRequest.data || customersRequest.data.sort_fields.includes(key),
))
const availableFilters = computed(() => FILTER_FIELDS.filter(({ fieldname }) =>
  !customersRequest.data || customersRequest.data.filter_fields.includes(fieldname),
))
const tabs = computed(() => labelTabs(
  TABS.filter(({ value, wholesale }) =>
    customersRequest.data ? customersRequest.data.tabs.includes(value) : !wholesale || b2bEnabled.value,
  ),
  customersRequest.data?.tab_counts,
  isSearched.value,
))
const canSeeCity = computed(() => availableFilters.value.some(({ fieldname }) => fieldname === 'city'))
const canSeeOrders = computed(() => availableSorts.value.some(({ key }) => key === 'orders'))
const canSeeSpend = computed(() => availableSorts.value.some(({ key }) => key === 'spent'))

watch(() => customersRequest.data, (data) => {
  if (!data) return
  if (!data.tabs.includes(tab.value)) tab.value = 'all'
  if (!data.sort_fields.includes(sort.value.key)) sort.value = { key: 'since', direction: 'desc' }
  const visibleFilters = filters.value.filter(([field]) => data.filter_fields.includes(field))
  if (visibleFilters.length !== filters.value.length) {
    conditions.value = parseFilters(availableFilters.value, visibleFilters)
    filters.value = visibleFilters
  }
})

// "Try a different search term" is a lie on a store nobody has bought from yet,
// which is the state this list is most often first seen in.
const isSearched = computed(() => Boolean(search.value) || filters.value.length > 0)
const isFiltered = computed(() => isSearched.value || tab.value !== 'all')
const isSearchOnly = computed(() => Boolean(search.value) && !filters.value.length)
// A search on a tab names the tab, so the merchant knows the rest of the list was not searched.
function searchTitle() {
  if (tab.value === 'all') return __('No customers match "{0}"', [search.value])
  const tabLabel = TABS.find((entry) => entry.value === tab.value)?.label
  return __('No customers match "{0}" in {1}', [search.value, tabLabel])
}

const emptyFiltered = computed(() => {
  if (!isSearched.value) return EMPTY_TABS[tab.value] ?? {}
  return {
    title: isSearchOnly.value ? searchTitle() : __('No customers match these filters'),
    description: isSearchOnly.value
      ? __('Try another search.')
      : search.value ? __('Try another search, or change the filters.') : __('Try other filters.'),
  }
})

// Clearing keeps the tab: the merchant chose it, and "Search all" is its own button.
function clearFilters() {
  search.value = ''
  conditions.value = []
  filters.value = []
}

// nextSort starts a column high to low; a name reads a to z.
const toggleSort = (key) =>
  (sort.value = key === 'name' && sort.value.key !== 'name' ? { key, direction: 'asc' } : nextSort(sort.value, key))
const directionFor = (key) => (sort.value.key === key ? sort.value.direction : null)

// Hide badges that only repeat the active tab filter.
function wholesaleBadge(item) {
  if (item.b2b_status === 'Pending' && tab.value !== 'b2b_pending') return wholesaleStatus('Pending')
  if (item.b2b_status === 'Approved' && tab.value !== 'b2b') return wholesaleStatus('Approved')
  return null
}

function customerSubline(item) {
  return [item.company_name, item.email].filter(Boolean).join(' · ')
}

const isMobile = useIsMobile()
const isWide = usePageQuery('(min-width: 1024px)')
const isWidest = usePageQuery('(min-width: 1280px)')

const columns = computed(() => {
  const city = canSeeCity.value
  const orders = canSeeOrders.value
  const spend = canSeeSpend.value
  const figures = [...(orders ? ['5rem'] : []), ...(spend ? ['8rem'] : [])]
  return {
    base: ['minmax(0,1fr)', ...(orders || spend ? ['auto'] : [])],
    sm: ['minmax(12rem,1fr)', ...figures],
    lg: ['minmax(12rem,1fr)', ...(city ? ['8rem'] : []), ...figures, '9rem'],
    xl: [
      'minmax(14rem,2fr)', ...(city ? ['minmax(8rem,1fr)'] : []), ...figures,
      ...(orders ? ['minmax(7rem,1fr)'] : []), 'minmax(9rem,1fr)',
    ],
  }
})
const skeletonColumns = computed(() =>
  columns.value[isMobile.value ? 'base' : isWidest.value ? 'xl' : isWide.value ? 'lg' : 'sm'].length,
)
</script>

<template>
  <!-- No header actions: a customer record is created the moment a shopper checks out
       (commera/core.py's _create_party_for_user), and there is no export endpoint. -->
  <AppPageHeader :title="__('Customers')" />

  <PageBody>
    <ListToolbar>
      <template #tabs><ListTabs v-model="tab" :options="tabs" /></template>
      <template #search>
        <SearchInput v-model="search" class="w-full" :placeholder="__('Search customers')" />
      </template>
      <div class="max-w-full">
        <Filter v-model="conditions" doctype="Customer" :fields="availableFilters" />
      </div>
      <ListSortButton v-model="sort" :choices="availableSorts" />
    </ListToolbar>
    <FilterChips v-model="conditions" :fields="availableFilters" :clearable="rows.length > 0" />

    <!-- An empty result keeps no header row floating above the empty state. -->
    <ScrollArea
      v-if="customersRequest.loading || rows.length"
      v-scroll-fade
      orientation="horizontal"
      class="mt-3"
    >
      <List :row-height="Math.max(ia.density, 44)" :columns="columns">
        <!-- gray-6: frappe-ui's gray-5 header is 4.18:1, under AA for 13px text. style.css carries it to
             the sort buttons, which paint their own ink. -->
        <ListHeader class="text-ink-gray-6">
          <ListHeaderCellSort :direction="directionFor('name')" @click="toggleSort('name')">
            {{ __('Customer') }}
          </ListHeaderCellSort>
          <ListHeaderCell v-if="canSeeCity" class="max-lg:hidden">{{ __('City') }}</ListHeaderCell>
          <ListHeaderCellSort
            v-if="canSeeOrders"
            :class="{ 'max-sm:hidden': canSeeSpend }"
            align="end"
            :direction="directionFor('orders')"
            @click="toggleSort('orders')"
          >
            <Tooltip :text="__('Every order except cancelled ones')">
              <span>{{ __('Orders') }}</span>
            </Tooltip>
          </ListHeaderCellSort>
          <ListHeaderCellSort v-if="canSeeSpend" align="end" :direction="directionFor('spent')" @click="toggleSort('spent')">
            <Tooltip :text="__('Payments received, less refunds. Unpaid orders are excluded.')">
              <span>{{ __('Spent') }}</span>
            </Tooltip>
          </ListHeaderCellSort>
          <ListHeaderCellSort
            v-if="canSeeOrders"
            class="max-xl:hidden ps-6"
            :direction="directionFor('last_order')"
            @click="toggleSort('last_order')"
          >
            {{ __('Last order') }}
          </ListHeaderCellSort>
          <ListHeaderCellSort class="max-lg:hidden ps-6" :direction="directionFor('since')" @click="toggleSort('since')">
            {{ __('Customer since') }}
          </ListHeaderCellSort>
        </ListHeader>
        <ListSkeleton v-if="customersRequest.loading && !rows.length" :columns="skeletonColumns" />
        <ListRows v-else :items="rows" row-key="id" v-slot="{ item }">
          <ListRow :route="customerRoute(item.id)" :value="item.id">
            <ListCell>
              <!-- No avatar: a customer has no photo, and an initial tells the merchant nothing. -->
              <div class="min-w-0">
                <div class="flex min-w-0 items-center gap-2">
                  <p class="truncate text-base text-ink-gray-8 rtl:text-right" dir="auto" :title="item.name">
                    {{ item.name }}
                  </p>
                  <StatusBadge v-if="wholesaleBadge(item)" class="shrink-0" :status="wholesaleBadge(item)" />
                </div>
                <p v-if="customerSubline(item)" class="truncate text-sm text-ink-gray-6" :title="customerSubline(item)">
                  {{ customerSubline(item) }}
                </p>
              </div>
            </ListCell>
            <ListCell v-if="canSeeCity" class="max-lg:hidden">
              <span class="truncate text-base text-ink-gray-7">{{ item.city ?? '—' }}</span>
            </ListCell>
            <ListCell v-if="canSeeOrders" :class="{ 'max-sm:hidden': canSeeSpend }">
              <span class="w-full text-end text-base text-ink-gray-7 tabular-nums">{{ item.orders }}</span>
            </ListCell>
            <ListCell v-if="canSeeSpend">
              <div class="w-full text-end">
                <p class="text-base text-ink-gray-8 tabular-nums">{{ money(item.spent) }}</p>
                <!-- On a phone the line under Spent says why ₹0 is ₹0, since Spent counts only money kept. -->
                <p class="text-sm text-ink-gray-6 tabular-nums sm:hidden">{{ orderCountLine(item) }}</p>
              </div>
            </ListCell>
            <ListCell v-if="canSeeOrders" class="max-xl:hidden ps-6">
              <span class="text-base text-ink-gray-7 tabular-nums">{{ item.last_order ? shortDate(item.last_order) : '—' }}</span>
            </ListCell>
            <ListCell class="max-lg:hidden ps-6">
              <span class="text-base text-ink-gray-6 tabular-nums">{{ shortDate(item.since) }}</span>
            </ListCell>
          </ListRow>
        </ListRows>
      </List>
    </ScrollArea>

    <ListPagination v-if="total" v-model:page="page" v-model:page-size="pageSize" :total="total" />

    <EmptyState
      v-if="!customersRequest.loading && !rows.length"
      icon="lucide-users"
      :title="__('No customers yet')"
      :description="__('Shoppers show up here once they check out.')"
      :filtered="isFiltered"
      :filtered-icon="isSearched ? 'lucide-search-x' : 'lucide-users'"
      :filtered-title="emptyFiltered.title"
      :filtered-description="emptyFiltered.description"
      clearable
      :clear-label="isSearchOnly ? __('Clear search') : __('Clear filters')"
      :clear-quiet="isSearchOnly && tab !== 'all'"
      @clear="clearFilters"
    >
      <template v-if="isSearchOnly && tab !== 'all'" #actions>
        <Button :label="__('Search all customers')" variant="subtle" theme="gray" @click="tab = 'all'" />
      </template>
    </EmptyState>
  </PageBody>
</template>
