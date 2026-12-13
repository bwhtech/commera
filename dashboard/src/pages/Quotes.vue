<script setup>
import { computed, ref, watch } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import { Button, ScrollArea } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from 'frappe-ui/list'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ListTabs from '../components/ListTabs.vue'
import ListPagination from '../components/ListPagination.vue'
import ListSkeleton from '../components/ListSkeleton.vue'
import ResponsiveButton from '../components/ResponsiveButton.vue'
import StatusBadge from '../components/StatusBadge.vue'
import EmptyState from '../components/EmptyState.vue'
import SearchInput from '../components/SearchInput.vue'
import ListToolbar from '../components/list/ListToolbar.vue'
import { labelTabs } from '../components/order/orderView'
import { useAdminRead } from '../data/api'
import { b2bEnabled } from '../data/boot'
import { errorMessage } from '../data/errors'
import { count, moneyIn, quoteDisplayId, shortDate } from '../data/format'
import { __ } from '../data/translation'
import { quoteRoute } from '../ia/routes'
import { openSettings } from '../ia/settings'
import { ia } from '../ia/store'
import { useIsMobile } from '../utils/useIsMobile'
import { useListQuery, useListScroll } from '../utils/useListQuery'

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Requested'), value: 'requested', counted: true },
  { label: __('Quoted'), value: 'quoted', counted: true },
  { label: __('Accepted'), value: 'accepted' },
  { label: __('Closed'), value: 'closed' },
]

const EMPTY_TABS = {
  requested: {
    title: __('No open quote requests'),
    description: __('New quote requests from wholesale buyers appear here for pricing.'),
  },
  quoted: {
    title: __('No sent quotes waiting'),
    description: __('Quotes waiting for buyer acceptance show up here.'),
  },
  accepted: {
    title: __('No accepted quotes yet'),
    description: __('Quotes converted into sales orders show up here.'),
  },
  closed: {
    title: __('No closed quotes'),
    description: __('Declined and expired quotes show up here.'),
  },
}

const { tab, search, page, pageSize } = useListQuery({
  tab: 'all',
  search: '',
  page: 1,
  pageSize: 20,
})

const quotesRequest = useAdminRead('b2b.get_quotes', {
  params: () => ({
    status: tab.value === 'all' ? undefined : tab.value,
    search: search.value || undefined,
    start: (page.value - 1) * pageSize.value,
    page_length: pageSize.value,
  }),
  refetch: true,
})

const query = ref(search.value)
watch(search, (value) => (query.value = value))
watch(query, (value) => {
  if (!quotesRequest.loading) search.value = value
})
watch(
  () => quotesRequest.loading,
  (loading) => {
    if (!loading) search.value = query.value
  },
)
watch([search, tab], () => (page.value = 1))

const rows = computed(() => quotesRequest.data?.quotes ?? [])
const total = computed(() => quotesRequest.data?.total ?? 0)
useListScroll(rows)

const isMobile = useIsMobile()
const isWide = useMediaQuery('(min-width: 1024px)')
const skeletonColumns = computed(() => {
  if (isMobile.value) return 2
  return isWide.value ? 6 : 4
})

const isSearched = computed(() => Boolean(search.value))
const isFiltered = computed(() => isSearched.value || tab.value !== 'all')
const tabs = computed(() => labelTabs(TABS, quotesRequest.data?.tab_counts, isSearched.value))

const emptyFiltered = computed(() => {
  if (!isSearched.value) return EMPTY_TABS[tab.value] ?? {}
  return {
    title: __('No quotes match "{0}"', [search.value]),
    description: __('Try another search term or switch tabs.'),
  }
})

function statusKey(status) {
  return String(status || 'requested').toLowerCase()
}

function unitCount(value) {
  return value === 1 ? __('1 unit') : __('{0} units', [count(value)])
}

function clearSearch() {
  search.value = ''
  query.value = ''
}
</script>

<template>
  <AppPageHeader :title="__('Quotes')">
    <template #actions>
      <ResponsiveButton
        :label="__('B2B settings')"
        icon="lucide-sliders-horizontal"
        variant="subtle"
        theme="gray"
        @click="openSettings('b2b')"
      />
    </template>
  </AppPageHeader>

  <PageBody width="full" class="flex min-h-0 flex-1 flex-col">
    <div
      v-if="!b2bEnabled"
      class="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-5 border border-outline-gray-2 bg-surface-gray-1 px-4 py-3"
    >
      <div class="min-w-0">
        <p class="text-base font-medium text-ink-gray-8">{{ __('B2B mode is off') }}</p>
        <p class="text-sm text-ink-gray-6">
          {{ __('Enable B2B mode in settings to accept quote requests and invoice orders.') }}
        </p>
      </div>
      <Button :label="__('Configure B2B')" variant="solid" @click="openSettings('b2b')" />
    </div>

    <ListToolbar>
      <template #tabs><ListTabs v-model="tab" :options="tabs" /></template>
      <template #search>
        <SearchInput v-model="query" class="w-full" :placeholder="__('Search quotes')" />
      </template>
    </ListToolbar>

    <!-- An empty result keeps no orphaned column header floating above the empty state. -->
    <ScrollArea
      v-if="quotesRequest.loading || rows.length"
      v-scroll-fade
      orientation="horizontal"
      class="mt-3 min-h-0 flex-1"
    >
      <List
        :row-height="isMobile ? 58 : Math.max(ia.density, 48)"
        :columns="{
          base: ['minmax(0,1fr)', 'auto'],
          sm: ['minmax(12rem,1.5fr)', '7rem', '8rem', '7.5rem'],
          lg: ['minmax(13rem,1.7fr)', 'minmax(8rem,1fr)', '7rem', '8rem', '8rem', '8rem'],
        }"
      >
        <ListHeader class="text-ink-gray-6">
          <ListHeaderCell>{{ __('Quote') }}</ListHeaderCell>
          <ListHeaderCell class="max-lg:hidden">{{ __('PO') }}</ListHeaderCell>
          <ListHeaderCell class="max-sm:hidden">{{ __('Status') }}</ListHeaderCell>
          <ListHeaderCell class="justify-end text-end">{{ __('Total') }}</ListHeaderCell>
          <ListHeaderCell class="max-sm:hidden ps-6">{{ __('Valid until') }}</ListHeaderCell>
          <ListHeaderCell class="max-lg:hidden ps-6">{{ __('Requested') }}</ListHeaderCell>
        </ListHeader>

        <ListSkeleton v-if="quotesRequest.loading && !rows.length" :columns="skeletonColumns" />
        <ListRows v-else :items="rows" row-key="name" v-slot="{ item }">
          <ListRow :route="quoteRoute(item.name)" :value="item.name">
            <ListCell>
              <div class="min-w-0">
                <p class="truncate text-base font-medium text-ink-gray-8" dir="auto">
                  {{ item.customer_name }}
                </p>
                <p class="truncate text-sm text-ink-gray-6">
                  <span>{{ quoteDisplayId(item.name) }}</span>
                  <span class="sm:hidden tabular-nums">
                    · {{ unitCount(item.item_count) }}<template v-if="item.po_no"> · {{ item.po_no }}</template>
                  </span>
                </p>
              </div>
            </ListCell>
            <ListCell class="max-lg:hidden">
              <div class="min-w-0">
                <p class="truncate text-sm text-ink-gray-7">{{ item.po_no || '—' }}</p>
                <p v-if="item.payment_terms" class="truncate text-xs text-ink-gray-5">{{ item.payment_terms }}</p>
              </div>
            </ListCell>
            <ListCell class="max-sm:hidden">
              <StatusBadge :status="statusKey(item.status)" />
            </ListCell>
            <ListCell>
              <div class="flex w-full flex-col items-end gap-0.5 text-end">
                <p class="text-base text-ink-gray-8 tabular-nums">
                  <span v-if="statusKey(item.status) === 'requested'" class="me-1 text-xs font-normal text-ink-gray-5">{{ __('Est.') }}</span>{{ moneyIn(item.total, item.currency) }}
                </p>
                <p class="text-xs text-ink-gray-5 tabular-nums max-sm:hidden">{{ unitCount(item.item_count) }}</p>
                <StatusBadge class="sm:hidden" :status="statusKey(item.status)" />
              </div>
            </ListCell>
            <ListCell class="max-sm:hidden ps-6">
              <span class="text-sm text-ink-gray-7 tabular-nums">
                {{ statusKey(item.status) === 'requested' || !item.valid_till ? '—' : shortDate(item.valid_till) }}
              </span>
            </ListCell>
            <ListCell class="max-lg:hidden ps-6">
              <span class="text-sm text-ink-gray-6 tabular-nums">{{ shortDate(item.date) }}</span>
            </ListCell>
          </ListRow>
        </ListRows>
      </List>
    </ScrollArea>

    <ListPagination v-if="total" v-model:page="page" v-model:page-size="pageSize" :total="total" />

    <EmptyState
      v-if="!quotesRequest.loading && quotesRequest.error && !rows.length"
      icon="lucide-triangle-alert"
      :title="__('Could not load quotes')"
      :description="errorMessage(quotesRequest.error)"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" @click="quotesRequest.reload()" />
    </EmptyState>

    <EmptyState
      v-else-if="!quotesRequest.loading && !rows.length"
      icon="lucide-file-text"
      :title="__('No quote requests yet')"
      :description="__('Quote requests from buyers appear here.')"
      :filtered="isFiltered"
      :filtered-icon="isSearched ? 'lucide-search-x' : 'lucide-file-text'"
      :filtered-title="emptyFiltered.title"
      :filtered-description="emptyFiltered.description"
      :clearable="isSearched"
      :clear-label="__('Clear search')"
      @clear="clearSearch"
    >
      <template v-if="!b2bEnabled && !isFiltered" #actions>
        <Button :label="__('Enable B2B mode')" variant="solid" @click="openSettings('b2b')" />
      </template>
    </EmptyState>
  </PageBody>
</template>
