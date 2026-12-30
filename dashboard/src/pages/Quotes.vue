<script setup>
import { Button } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import ResponsiveButton from '../components/ResponsiveButton.vue'
import StatusBadge from '../components/StatusBadge.vue'
import { useResourceList } from '../data/useResourceList'
import { b2bEnabled, b2bQuotesEnabled } from '../data/boot'
import { count, label, moneyIn, quoteDisplayId, quoteStatusKey, shortDate } from '../data/format'
import { __ } from '../data/translation'
import { quoteRoute } from '../ia/routes'
import { openSettings } from '../ia/settings'
import { ia } from '../ia/store'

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

const SORT_CHOICES = [
  { key: 'default', direction: 'desc', label: __('Priority') },
  { key: 'date', direction: 'desc', label: __('Newest') },
  { key: 'buyer', direction: 'asc', label: __('Buyer, A to Z') },
  { key: 'total', direction: 'desc', label: __('Total, high to low') },
  { key: 'units', direction: 'desc', label: __('Most units') },
  { key: 'valid_till', direction: 'asc', label: __('Expiring soonest') },
]

// quotes.effective_quote_status values; the Filter shows the badge words and sends these back.
const QUOTE_STATUSES = ['Requested', 'Quoted', 'Accepted', 'Declined', 'Superseded', 'Expired']
const statusLabel = (status) => label(quoteStatusKey(status))
const STATUS_VALUES = Object.fromEntries(QUOTE_STATUSES.map((status) => [statusLabel(status), status]))

const FILTER_FIELDS = [
  { fieldname: 'date', label: __('Date'), fieldtype: 'Date' },
  { fieldname: 'grand_total', label: __('Total'), fieldtype: 'Currency' },
  { fieldname: 'status', label: __('Status'), fieldtype: 'Select', options: QUOTE_STATUSES.map(statusLabel).join('\n') },
]

function toServerConditions(filters) {
  return filters.map(([fieldname, operator, value]) => {
    if (fieldname !== 'status' || operator === 'is') return [fieldname, operator, value]
    const toValue = (text) => STATUS_VALUES[text] ?? text
    return [fieldname, operator, Array.isArray(value) ? value.map(toValue) : toValue(value)]
  })
}

// Below sm the buyer and status stack under the quote; Units and Valid until join from lg.
const columns = [
  { key: 'quote', label: __('Quote'), width: { base: 'minmax(0,1fr)', sm: '8rem' }, sortKey: 'date' },
  {
    key: 'buyer',
    label: __('Buyer'),
    width: { sm: 'minmax(10rem,1fr)', lg: 'minmax(12rem,1fr)' },
    hideBelow: 'sm',
    sortKey: 'buyer',
  },
  { key: 'status', label: __('Status'), width: '6.5rem', hideBelow: 'sm' },
  { key: 'units', label: __('Units'), width: '6rem', hideBelow: 'lg', align: 'end', sortKey: 'units' },
  {
    key: 'valid_till',
    label: __('Valid until'),
    width: '7.5rem',
    hideBelow: 'lg',
    headerClass: 'lg:ps-4',
    cellClass: 'lg:ps-4',
    sortKey: 'valid_till',
  },
  { key: 'total', label: __('Total'), width: { base: 'auto', sm: '8rem' }, align: 'end', sortKey: 'total' },
]

const list = useResourceList({
  endpoint: 'b2b.get_quotes',
  rowsKey: 'quotes',
  rowKey: 'name',
  tabs: TABS,
  emptyTabs: EMPTY_TABS,
  emptyMessages: { searchAll: (q) => __('No quotes match "{0}"', [q]) },
  defaultSort: { key: 'default', direction: 'desc' },
  ascSortKeys: ['buyer', 'valid_till'],
  filterFields: FILTER_FIELDS,
  quiet: true,
  params: ({ tab, search, sort, page, pageSize, filters }) => ({
    status: tab === 'all' ? undefined : tab,
    search: search || undefined,
    sort_by: sort.key,
    sort_order: sort.direction,
    conditions: filters.length ? JSON.stringify(toServerConditions(filters)) : undefined,
    start: (page - 1) * pageSize,
    page_length: pageSize,
  }),
})

function unitCount(value) {
  return value === 1 ? __('1 unit') : __('{0} units', [count(value)])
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
    <!-- Min widths keep the 1fr buyer track from collapsing under the fixed columns. -->
    <ResourceList
      :list="list"
      :columns="columns"
      :row-route="(item) => quoteRoute(item.name)"
      :row-height="Math.max(ia.density, 52)"
      list-class="sm:min-w-[38rem] lg:min-w-[52rem]"
      :search-placeholder="__('Search quotes')"
      filter-doctype="Quotation"
      :sort-choices="SORT_CHOICES"
      empty-icon="lucide-file-text"
      :empty-title="__('No quotes yet')"
      :empty-description="__('Approved wholesale buyers can request a quote from their cart.')"
      :search-all-label="__('View all quotes')"
      :error-title="__('Quotes could not be loaded')"
    >
      <template #banner>
        <div
          v-if="!b2bEnabled || !b2bQuotesEnabled"
          class="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-5 border border-outline-gray-2 bg-surface-gray-1 px-4 py-3"
        >
          <div class="min-w-0">
            <p class="text-base-medium text-ink-gray-8">
              {{ !b2bEnabled ? __('Wholesale is off') : __('Wholesale quotes are off') }}
            </p>
            <p class="text-sm text-ink-gray-6">
              {{
                !b2bEnabled
                  ? __('Buyers cannot see wholesale prices, request quotes, or pay existing quotes.')
                  : __('Buyers cannot request new quotes or pay existing open quotes, and reminders are paused.')
              }}
            </p>
          </div>
          <Button :label="__('Open wholesale settings')" variant="subtle" theme="gray" @click="openSettings('wholesale')" />
        </div>
      </template>

      <template #cell-quote="{ item }">
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <p class="truncate text-base-medium tabular-nums text-ink-gray-8">{{ quoteDisplayId(item.name) }}</p>
            <StatusBadge class="shrink-0 sm:hidden" :status="quoteStatusKey(item.status)" />
          </div>
          <p class="truncate text-sm tabular-nums text-ink-gray-6 max-sm:hidden">{{ shortDate(item.date) }}</p>
          <p class="truncate text-sm text-ink-gray-6 sm:hidden" dir="auto">
            {{ item.company_name }}<template v-if="item.po_no"> · {{ item.po_no }}</template>
          </p>
        </div>
      </template>

      <template #cell-buyer="{ item }">
        <div class="min-w-0">
          <p class="truncate text-base-medium text-ink-gray-8" dir="auto" :title="item.company_name">
            {{ item.company_name }}
          </p>
          <p class="truncate text-sm text-ink-gray-6" dir="auto">
            {{ item.customer_name }}<template v-if="item.po_no"> · {{ item.po_no }}</template>
          </p>
        </div>
      </template>

      <template #cell-status="{ item }">
        <StatusBadge :status="quoteStatusKey(item.status)" />
      </template>

      <template #cell-units="{ item }">
        <span class="text-base tabular-nums text-ink-gray-7">{{ unitCount(item.unit_count) }}</span>
      </template>

      <template #cell-valid_till="{ item }">
        <span class="text-base tabular-nums text-ink-gray-7">
          {{ item.status === 'Quoted' && item.valid_till ? shortDate(item.valid_till) : '—' }}
        </span>
      </template>

      <template #cell-total="{ item }">
        <div class="w-full text-end">
          <p class="text-base-medium tabular-nums text-ink-gray-8">
            <span v-if="item.status === 'Requested'" class="me-1 text-sm font-normal text-ink-gray-6">{{ __('Est.') }}</span>{{ moneyIn(item.grand_total, item.currency) }}
          </p>
          <p class="text-sm tabular-nums text-ink-gray-6 sm:hidden">{{ unitCount(item.unit_count) }}</p>
        </div>
      </template>
    </ResourceList>
  </PageBody>
</template>
