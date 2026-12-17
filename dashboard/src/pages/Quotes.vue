<script setup>
import { computed, ref, watch } from 'vue'
import { usePageQuery } from '../utils/pageWidth'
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
import { b2bEnabled, b2bQuotesEnabled } from '../data/boot'
import { errorMessage } from '../data/errors'
import { count, moneyIn, quoteDisplayId, quoteStatusKey, shortDate } from '../data/format'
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
    description: __('New requests from wholesale buyers appear here.'),
  },
  quoted: {
    title: __('No quotes waiting on buyers'),
    description: __('Sent quotes awaiting payment appear here.'),
  },
  accepted: {
    title: __('No accepted quotes yet'),
    description: __('Orders placed from quotes appear here.'),
  },
  closed: {
    title: __('No closed quotes'),
    description: __('Declined, expired, and replaced quotes appear here.'),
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
const isWide = usePageQuery('(min-width: 1024px)')

const columns = {
  base: ['minmax(0,1fr)', 'auto'],
  sm: ['7.5rem', 'minmax(10rem,1fr)', '6.5rem', '7.5rem'],
  lg: ['7.5rem', 'minmax(12rem,1fr)', '6.5rem', '6rem', '7rem', '8rem'],
}
const skeletonColumns = computed(() => (isMobile.value ? 2 : isWide.value ? 6 : 4))

const isSearched = computed(() => Boolean(search.value))
const isFiltered = computed(() => isSearched.value || tab.value !== 'all')
const tabs = computed(() => labelTabs(TABS, quotesRequest.data?.tab_counts, isSearched.value))

const emptyFiltered = computed(() => {
  if (!isSearched.value) return EMPTY_TABS[tab.value] ?? {}
  return {
    title: __('No quotes match "{0}"', [search.value]),
    description: __('Try another search or switch tabs.'),
  }
})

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
        :label="__('Wholesale settings')"
        icon="lucide-sliders-horizontal"
        variant="subtle"
        theme="gray"
        @click="openSettings('wholesale')"
      />
    </template>
  </AppPageHeader>

  <PageBody>
    <div
      v-if="!b2bEnabled || !b2bQuotesEnabled"
      class="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-5 border border-outline-gray-2 bg-surface-gray-1 px-4 py-3"
    >
      <div class="min-w-0">
        <p class="text-base font-medium text-ink-gray-8">
          {{ !b2bEnabled ? __('Wholesale is off') : __('Quote requests are off') }}
        </p>
        <p class="text-sm text-ink-gray-6">
          {{ __("Buyers can't request quotes.") }}
        </p>
      </div>
      <Button
        :label="__('Open settings')"
        variant="subtle"
        theme="gray"
        @click="openSettings('wholesale')"
      />
    </div>

    <ListToolbar>
      <template #tabs><ListTabs v-model="tab" :options="tabs" /></template>
      <template #search>
        <SearchInput v-model="query" class="w-full" :placeholder="__('Search quotes')" />
      </template>
    </ListToolbar>

    <EmptyState
      v-if="quotesRequest.error"
      icon="lucide-triangle-alert"
      :title="__('Quotes could not be loaded')"
      :description="errorMessage(quotesRequest.error)"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" @click="quotesRequest.reload()" />
    </EmptyState>

    <ScrollArea
      v-else-if="quotesRequest.loading || rows.length"
      v-scroll-fade
      orientation="horizontal"
      class="mt-3"
    >
      <List :row-height="Math.max(ia.density, 52)" :columns="columns">
        <ListHeader class="text-ink-gray-6">
          <ListHeaderCell>{{ __('Quote') }}</ListHeaderCell>
          <ListHeaderCell class="max-sm:hidden">{{ __('Buyer') }}</ListHeaderCell>
          <ListHeaderCell class="max-sm:hidden">{{ __('Status') }}</ListHeaderCell>
          <ListHeaderCell class="max-lg:hidden">{{ __('Units') }}</ListHeaderCell>
          <ListHeaderCell class="max-lg:hidden">{{ __('Valid until') }}</ListHeaderCell>
          <ListHeaderCell class="justify-end">{{ __('Total') }}</ListHeaderCell>
        </ListHeader>

        <ListSkeleton v-if="quotesRequest.loading && !rows.length" :columns="skeletonColumns" />

        <ListRows v-else :items="rows" row-key="name" v-slot="{ item }">
          <ListRow :route="quoteRoute(item.name)" :value="item.name">
            <ListCell>
              <div class="min-w-0">
                <div class="flex items-center gap-2">
                  <p class="truncate text-base font-medium text-ink-gray-9 tabular-nums">
                    {{ quoteDisplayId(item.name) }}
                  </p>
                  <StatusBadge class="shrink-0 sm:hidden" :status="quoteStatusKey(item.status)" />
                </div>
                <p class="truncate text-xs text-ink-gray-5 tabular-nums max-sm:hidden">
                  {{ shortDate(item.date) }}
                </p>
                <p class="truncate text-sm text-ink-gray-6 sm:hidden">
                  {{ item.company_name }}<template v-if="item.po_no"> · {{ item.po_no }}</template>
                </p>
              </div>
            </ListCell>

            <ListCell class="max-sm:hidden">
              <div class="min-w-0">
                <p class="truncate text-base font-medium text-ink-gray-8">{{ item.company_name }}</p>
                <p class="truncate text-xs text-ink-gray-5">
                  {{ item.customer_name }}<template v-if="item.po_no"> · {{ item.po_no }}</template>
                </p>
              </div>
            </ListCell>

            <ListCell class="max-sm:hidden">
              <StatusBadge :status="quoteStatusKey(item.status)" />
            </ListCell>

            <ListCell class="max-lg:hidden">
              <span class="text-base text-ink-gray-7 tabular-nums">{{ unitCount(item.unit_count) }}</span>
            </ListCell>

            <ListCell class="max-lg:hidden">
              <span class="text-base text-ink-gray-7 tabular-nums">
                {{ item.status === 'Quoted' && item.valid_till ? shortDate(item.valid_till) : '—' }}
              </span>
            </ListCell>

            <ListCell>
              <div class="w-full text-end">
                <p class="text-base font-medium text-ink-gray-9 tabular-nums">
                  <span v-if="item.status === 'Requested'" class="me-1 text-xs font-normal text-ink-gray-5">{{ __('Est.') }}</span>{{ moneyIn(item.grand_total, item.currency) }}
                </p>
                <p class="text-xs text-ink-gray-5 tabular-nums sm:hidden">
                  {{ unitCount(item.unit_count) }}
                </p>
              </div>
            </ListCell>
          </ListRow>
        </ListRows>
      </List>
    </ScrollArea>

    <ListPagination
      v-if="total"
      v-model:page="page"
      v-model:page-size="pageSize"
      :total="total"
    />

    <EmptyState
      v-if="!quotesRequest.loading && !quotesRequest.error && !rows.length"
      icon="lucide-file-text"
      :title="isFiltered ? emptyFiltered.title : __('No quotes yet')"
      :description="
        isFiltered
          ? emptyFiltered.description
          : __('Approved wholesale buyers can request a quote from their cart.')
      "
    >
      <Button v-if="isSearched" :label="__('Clear search')" variant="subtle" theme="gray" @click="clearSearch" />
      <Button
        v-else-if="tab !== 'all'"
        :label="__('View all quotes')"
        variant="subtle"
        theme="gray"
        @click="tab = 'all'"
      />
    </EmptyState>
  </PageBody>
</template>
