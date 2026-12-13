<script setup>
import { computed, ref, watch } from 'vue'
import { Button, ScrollArea, Tooltip } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListHeaderCellSort, ListRow, ListRows } from 'frappe-ui/list'
import { useMediaQuery, watchDebounced } from '@vueuse/core'
import { Filter, parseFilters, serializeFilters } from '@framework/ui/Filter'
import AppPageHeader from '../components/AppPageHeader.vue'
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
import { money, shortDate } from '../data/format'
import StatusBadge from '../components/StatusBadge.vue'
import { __ } from '../data/translation'
import { useIsMobile } from '../utils/useIsMobile'
import { useListQuery, useListScroll } from '../utils/useListQuery'
import { ia } from '../ia/store'
import { customerRoute } from '../ia/routes'

const BASE_TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Repeat'), value: 'repeat' },
  { label: __('No orders yet'), value: 'no_orders', counted: true },
]

const TABS = computed(() =>
  b2bEnabled.value
    ? [
        { label: __('All'), value: 'all' },
        { label: __('Repeat'), value: 'repeat' },
        { label: __('B2B'), value: 'b2b', counted: true },
        { label: __('Pending approval'), value: 'b2b_pending', counted: true },
        { label: __('No orders yet'), value: 'no_orders', counted: true },
      ]
    : BASE_TABS,
)

// What an empty tab says when nothing but the tab narrows the list.
const EMPTY_TABS = {
  repeat: { title: __('No repeat customers yet'), description: __('Customers with two or more paid orders show up here.') },
  no_orders: { title: __('Every customer has ordered'), description: __('Customers who have not ordered yet show up here.') },
  b2b: { title: __('No B2B accounts yet'), description: __('Approved and pending wholesale company accounts show up here.') },
  b2b_pending: { title: __('No B2B applications waiting'), description: __('New wholesale account requests awaiting review show up here.') },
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
const tabs = computed(() => labelTabs(TABS.value, customersRequest.data?.tab_counts, isSearched.value))

// "Try a different search term" is a lie on a store nobody has bought from yet,
// which is the state this list is most often first seen in.
const isSearched = computed(() => Boolean(search.value) || filters.value.length > 0)
const isFiltered = computed(() => isSearched.value || tab.value !== 'all')
const isSearchOnly = computed(() => Boolean(search.value) && !filters.value.length)
// A search on a tab names the tab, so the merchant knows the rest of the list was not searched.
function searchTitle() {
  if (tab.value === 'all') return __('No customers match "{0}"', [search.value])
  const tabLabel = TABS.value.find((entry) => entry.value === tab.value)?.label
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

// On the B2B tab, Approved is the default; badge only exceptions to reduce row noise.
function b2bBadgeStatus(item) {
  if (!item.b2b_status) return null
  if (item.b2b_status === 'Pending') return 'b2b_pending'
  if (item.b2b_status === 'Rejected') return 'rejected'
  return tab.value === 'b2b' ? null : 'approved'
}

const isMobile = useIsMobile()
const isWide = useMediaQuery('(min-width: 1024px)')
const isWidest = useMediaQuery('(min-width: 1280px)')

// The skeleton draws one cell per visible column: a phone shows two, a tablet three (City and
// Customer since join at lg, Last order at xl). Recheck this if the columns or their breakpoints change.
const skeletonColumns = computed(() => {
  if (isMobile.value) return 2
  if (isWidest.value) return 6
  return isWide.value ? 5 : 3
})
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
        <Filter v-model="conditions" doctype="Customer" :fields="FILTER_FIELDS" />
      </div>
      <ListSortButton v-model="sort" :choices="SORT_CHOICES" />
    </ListToolbar>
    <FilterChips v-model="conditions" :fields="FILTER_FIELDS" :clearable="rows.length > 0" />

    <!-- An empty result keeps no header row floating above the empty state. -->
    <ScrollArea
      v-if="customersRequest.loading || rows.length"
      v-scroll-fade
      orientation="horizontal"
      class="mt-3"
    >
      <!-- The first track's minimum is the room a name and email need; the grid holds that width
           and scrolls rather than collapsing the customer cell to nothing. A phone gets two columns:
           the customer, and what they spent with their order count under it. City and Customer since
           join at lg, Last order at xl, where the customer track is capped so the room goes to the dates. -->
      <List
        :row-height="isMobile ? 70 : Math.max(ia.density, 48)"
        :columns="{
          base: ['minmax(0,1fr)', 'auto'],
          sm: ['minmax(12rem,1fr)', '5rem', '8rem'],
          lg: ['minmax(12rem,1fr)', '8rem', '5rem', '8rem', '9rem'],
          xl: ['minmax(14rem,2fr)', 'minmax(8rem,1fr)', '5rem', '8rem', 'minmax(7rem,1fr)', 'minmax(9rem,1fr)'],
        }"
      >
        <!-- gray-6: frappe-ui's gray-5 header is 4.18:1, under AA for 13px text. style.css carries it to
             the sort buttons, which paint their own ink. -->
        <ListHeader class="text-ink-gray-6">
          <ListHeaderCellSort :direction="directionFor('name')" @click="toggleSort('name')">
            {{ __('Customer') }}
          </ListHeaderCellSort>
          <ListHeaderCell class="max-lg:hidden">{{ __('City') }}</ListHeaderCell>
          <ListHeaderCellSort
            class="max-sm:hidden"
            align="end"
            :direction="directionFor('orders')"
            @click="toggleSort('orders')"
          >
            <Tooltip :text="__('Every order except cancelled ones')">
              <span>{{ __('Orders') }}</span>
            </Tooltip>
          </ListHeaderCellSort>
          <ListHeaderCellSort align="end" :direction="directionFor('spent')" @click="toggleSort('spent')">
            <Tooltip :text="__('Payments received, less refunds. Unpaid orders are excluded.')">
              <span>{{ __('Spent') }}</span>
            </Tooltip>
          </ListHeaderCellSort>
          <ListHeaderCellSort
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
        <!-- `loading` flips on every param change and the request keeps the previous
             `data`, so guarding on it alone would blank a loaded table on each keystroke
             in the search box. The skeleton means first load only. -->
        <ListSkeleton v-if="customersRequest.loading && !rows.length" :columns="skeletonColumns" />
        <ListRows v-else :items="rows" row-key="id" v-slot="{ item }">
          <ListRow :route="customerRoute(item.id)" :value="item.id">
            <ListCell>
              <!-- No avatar: a customer has no photo, and an initial tells the merchant nothing. -->
              <div class="min-w-0">
                <div class="flex flex-col items-start gap-1 sm:flex-row sm:items-center sm:gap-2">
                  <p class="max-w-full truncate text-base text-ink-gray-8 rtl:text-right" dir="auto" :title="item.name">
                    {{ item.name }}
                  </p>
                  <StatusBadge
                    v-if="b2bBadgeStatus(item)"
                    class="shrink-0"
                    :status="b2bBadgeStatus(item)"
                  />
                </div>
                <p v-if="item.email" class="truncate text-sm text-ink-gray-6" :title="item.email">
                  {{ item.email }}
                </p>
              </div>
            </ListCell>
            <ListCell class="max-lg:hidden">
              <span class="truncate text-base text-ink-gray-7">{{ item.city ?? '—' }}</span>
            </ListCell>
            <ListCell class="max-sm:hidden">
              <span class="w-full text-end text-base text-ink-gray-7 tabular-nums">{{ item.orders }}</span>
            </ListCell>
            <ListCell>
              <div class="w-full text-end">
                <p class="text-base text-ink-gray-8 tabular-nums">{{ money(item.spent) }}</p>
                <p v-if="item.due_amount > 0 && item.spent === 0" class="hidden text-xs text-ink-amber-7 tabular-nums sm:block">
                  {{ __('{0} due', [money(item.due_amount)]) }}
                </p>
                <p v-else-if="item.orders > 0 && item.spent === 0" class="hidden text-xs text-ink-gray-5 sm:block">
                  {{ __('Payment due') }}
                </p>
                <!-- On a phone the line under Spent says why ₹0 is ₹0, since Spent counts only money kept. -->
                <p v-if="item.due_amount > 0 && item.spent === 0" class="text-sm text-ink-amber-7 tabular-nums sm:hidden">
                  {{ __('{0} due', [money(item.due_amount)]) }}
                </p>
                <p v-else class="text-sm text-ink-gray-6 tabular-nums sm:hidden">
                  {{ item.b2b_status && item.orders > 0 && item.spent === 0 ? __('Payment due') : orderCountLine(item) }}
                </p>
              </div>
            </ListCell>
            <ListCell class="max-xl:hidden ps-6">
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
