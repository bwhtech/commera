<script setup>
import { computed, ref, watch } from 'vue'
import { Avatar, ScrollArea } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListHeaderCellSort, ListRow, ListRows } from 'frappe-ui/list'
import { useMediaQuery } from '@vueuse/core'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ListTabs from '../components/ListTabs.vue'
import ListPagination from '../components/ListPagination.vue'
import ListSkeleton from '../components/ListSkeleton.vue'
import EmptyState from '../components/EmptyState.vue'
import SearchInput from '../components/SearchInput.vue'
import { useAdminRead } from '../data/api'
import { initialOf, money, shortDate } from '../data/format'
import { __ } from '../data/translation'
import { useIsMobile } from '../utils/useIsMobile'
import { useListQuery } from '../utils/useListQuery'
import { ia } from '../ia/store'
import { customerRoute } from '../ia/routes'

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Repeat'), value: 'repeat' },
  { label: __('No orders yet'), value: 'no_orders' },
]

const { tab, search, sort, page } = useListQuery({
  tab: 'all',
  search: '',
  sort: { key: 'since', direction: 'desc' },
  page: 1,
})
const pageSize = ref(20)

const customersRequest = useAdminRead('customers.get_customers', {
  params: () => ({
    tab: tab.value,
    search: search.value || undefined,
    sort_by: sort.value.key,
    sort_order: sort.value.direction,
    start: (page.value - 1) * pageSize.value,
    page_length: pageSize.value,
  }),
  refetch: true,
})

// A new search, tab or sort changes what page one is, so it sends you back to it.
watch([search, tab, sort], () => (page.value = 1))

const total = computed(() => customersRequest.data?.total ?? 0)
const rows = computed(() => customersRequest.data?.customers ?? [])

// "Try a different search term" is a lie on a store nobody has bought from yet,
// which is the state this list is most often first seen in.
const isFiltered = computed(() => Boolean(search.value) || tab.value !== 'all')
const filteredTitle = computed(() => {
  if (search.value) return __('No customers match that search')
  if (tab.value === 'repeat') return __('No repeat customers yet')
  return __('Every customer has ordered')
})

function clearFilters() {
  search.value = ''
  tab.value = 'all'
}

function toggleSort(key) {
  sort.value =
    sort.value.key === key
      ? { key, direction: sort.value.direction === 'asc' ? 'desc' : 'asc' }
      : { key, direction: key === 'name' ? 'asc' : 'desc' }
}

const directionFor = (key) => (sort.value.key === key ? sort.value.direction : null)

const orderCount = (count) => {
  if (!count) return __('No orders yet')
  return count === 1 ? __('1 order') : __('{0} orders', [count])
}

const isMobile = useIsMobile()
const isWide = useMediaQuery('(min-width: 1024px)')

// The skeleton draws one cell per visible column: a phone shows two, a tablet three (City and
// Customer since hide below lg) and a desktop five. Recheck this if the columns or their hidden breakpoints change.
const skeletonColumns = computed(() => {
  if (isMobile.value) return 2
  return isWide.value ? 5 : 3
})
</script>

<template>
  <!-- No header actions: a customer record is created the moment a shopper checks out
       (commera/core.py's _create_party_for_user), and there is no export endpoint. -->
  <AppPageHeader :title="__('Customers')" />

  <PageBody>
    <div class="flex flex-wrap items-center gap-2">
      <ListTabs v-model="tab" :options="TABS" />
      <SearchInput
        v-model="search"
        class="min-w-0 flex-1 basis-40 sm:ms-auto sm:w-56 sm:flex-none sm:basis-auto"
        :placeholder="__('Search customers')"
      />
    </div>

    <ScrollArea v-if="customersRequest.loading || rows.length" orientation="horizontal" class="mt-3">
      <!-- The first track's minimum is the room a name and email need; the grid holds that width
           and scrolls rather than collapsing the customer cell to nothing. A phone gets two columns:
           the customer, and what they spent with their order count under it. City and Customer since
           join at lg, where the content column has room for all five. -->
      <List
        :row-height="Math.max(ia.density, 44)"
        :columns="{
          base: ['minmax(0,1fr)', 'auto'],
          sm: ['minmax(12rem,1fr)', '5rem', '8rem'],
          lg: ['minmax(12rem,1fr)', '8rem', '5rem', '8rem', '9rem'],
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
            {{ __('Orders') }}
          </ListHeaderCellSort>
          <ListHeaderCellSort align="end" :direction="directionFor('spent')" @click="toggleSort('spent')">
            {{ __('Spent') }}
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
              <div class="flex min-w-0 items-center gap-2.5">
                <Avatar :label="item.name" size="sm">
                  <span class="flex size-full items-center justify-center">{{ initialOf(item.name) }}</span>
                </Avatar>
                <div class="min-w-0">
                  <p class="truncate text-base text-ink-gray-8 rtl:text-right" dir="auto" :title="item.name">
                    {{ item.name }}
                  </p>
                  <p v-if="item.email" class="truncate text-sm text-ink-gray-6" :title="item.email">
                    {{ item.email }}
                  </p>
                </div>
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
                <p class="text-sm text-ink-gray-6 tabular-nums sm:hidden">{{ orderCount(item.orders) }}</p>
              </div>
            </ListCell>
            <ListCell class="max-lg:hidden ps-6">
              <span class="text-base text-ink-gray-6">{{ shortDate(item.since) }}</span>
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
      :filtered="isFiltered"
      :filtered-title="filteredTitle"
      clearable
      @clear="clearFilters"
    />
  </PageBody>
</template>
