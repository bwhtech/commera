<script setup>
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import { shortDate } from '../data/format'
import { __ } from '../data/translation'
import { useResourceList } from '../data/useResourceList'
import { ia } from '../ia/store'
import { productRoute } from '../ia/routes'
import { labelsToKeys } from '../utils/conditionKeys'

// commera keeps no adjustment ledger of its own: this reads ERPNext's Stock Ledger Entry for the
// shop's warehouse, and the server names each entry's reason (inventory.get_stock_movements).
const REASON_LABELS = {
  Received: __('Received'),
  Sold: __('Sold'),
  Removed: __('Removed'),
  Transferred: __('Transferred'),
  'Stock count': __('Stock count'),
}
const REASON_KEYS = Object.fromEntries(Object.entries(REASON_LABELS).map(([key, label]) => [label, key]))

const TABS = [
  { label: __('All'), value: 'all' },
  { label: REASON_LABELS.Received, value: 'received', counted: true },
  { label: REASON_LABELS.Sold, value: 'sold', counted: true },
  { label: REASON_LABELS.Removed, value: 'removed', counted: true },
  { label: REASON_LABELS['Stock count'], value: 'stock_count', counted: true },
]

const EMPTY_TABS = {
  received: { title: __('No stock received yet'), description: __('Stock you add shows up here.') },
  sold: { title: __('No stock sold yet'), description: __('Stock that leaves with orders shows up here.') },
  removed: { title: __('No stock removed yet'), description: __('Stock you take away shows up here.') },
  stock_count: { title: __('No stock counts yet'), description: __('Counts that reset stock to an exact number show up here.') },
}

const SORT_CHOICES = [
  { key: 'date', direction: 'desc', label: __('Newest') },
  { key: 'date', direction: 'asc', label: __('Oldest') },
  { key: 'delta', direction: 'desc', label: __('Largest increase') },
  { key: 'delta', direction: 'asc', label: __('Largest decrease') },
  { key: 'product', direction: 'asc', label: __('Product, A to Z') },
]

const FILTER_FIELDS = [
  { fieldname: 'date', label: __('Date'), fieldtype: 'Date' },
  { fieldname: 'delta', label: __('Change'), fieldtype: 'Int' },
  { fieldname: 'reason', label: __('Reason'), fieldtype: 'Select', options: Object.values(REASON_LABELS).join('\n') },
]

const list = useResourceList({
  endpoint: 'inventory.get_stock_movements',
  rowsKey: 'rows',
  rowKey: 'name',
  tabs: TABS,
  emptyTabs: EMPTY_TABS,
  defaultSort: { key: 'date', direction: 'desc' },
  ascSortKeys: ['product', 'sku'],
  filterFields: FILTER_FIELDS,
  quiet: true,
  params: ({ tab, search, sort, page, pageSize, filters }) => ({
    tab,
    search: search || undefined,
    sort_by: sort.key,
    sort_order: sort.direction,
    conditions: filters.length ? JSON.stringify(labelsToKeys(filters, { reason: REASON_KEYS })) : undefined,
    start: (page - 1) * pageSize,
    page_length: pageSize,
  }),
})

const columns = [
  { key: 'date', label: __('Date'), width: '7rem', hideBelow: 'sm', sortKey: 'date' },
  { key: 'product', label: __('Product'), width: { base: 'minmax(0,1fr)', sm: 'minmax(14rem,1fr)' }, sortKey: 'product' },
  { key: 'sku', label: __('SKU'), width: '10rem', hideBelow: 'lg', sortKey: 'sku' },
  { key: 'delta', label: __('Change'), width: { base: 'auto', sm: '6rem' }, align: 'end', sortKey: 'delta' },
  { key: 'reason', label: __('Reason'), width: '10rem', hideBelow: 'sm', headerClass: 'sm:ps-6', cellClass: 'sm:ps-6' },
  { key: 'by', label: __('By'), width: '8rem', hideBelow: 'lg' },
]

const reasonLabel = (reason) => REASON_LABELS[reason] ?? reason
const mobileLine = (item) => [shortDate(item.date), reasonLabel(item.reason), item.sku].filter(Boolean).join(' · ')
const rowRoute = (item) => (item.product_name ? productRoute(item.product_name) : undefined)
</script>

<template>
  <AppPageHeader :title="__('Adjustments')" back-to="/inventory" />

  <PageBody>
    <ResourceList
      :list="list"
      :columns="columns"
      :row-route="rowRoute"
      :row-height="{ desktop: Math.max(ia.density, 44) }"
      row-class="max-sm:py-2.5"
      list-class="sm:min-w-[42rem] lg:min-w-[54rem]"
      :search-placeholder="__('Search SKU or product')"
      filter-doctype="Stock Ledger Entry"
      :sort-choices="SORT_CHOICES"
      :skeleton="{ lines: 2 }"
      empty-icon="lucide-history"
      :empty-title="__('No adjustments yet')"
      :search-all-label="__('Search all adjustments')"
    >
      <template #cell-date="{ item }">
        <span class="text-base text-ink-gray-7 tabular-nums">{{ shortDate(item.date) }}</span>
      </template>

      <template #cell-product="{ item }">
        <div class="min-w-0">
          <p class="truncate text-base-medium text-ink-gray-8" dir="auto" :title="item.product">{{ item.product }}</p>
          <p class="truncate text-sm text-ink-gray-6 tabular-nums sm:hidden">{{ mobileLine(item) }}</p>
        </div>
      </template>

      <template #cell-sku="{ item }">
        <span class="truncate text-base text-ink-gray-7">{{ item.sku }}</span>
      </template>

      <template #cell-delta="{ item }">
        <span class="text-base tabular-nums" :class="item.delta > 0 ? 'text-ink-green-7' : 'text-ink-red-7'">
          {{ item.delta > 0 ? '+' : '' }}{{ item.delta }}
        </span>
      </template>

      <template #cell-reason="{ item }">
        <span class="truncate text-base text-ink-gray-7">{{ reasonLabel(item.reason) }}</span>
      </template>

      <template #cell-by="{ item }">
        <span class="truncate text-base text-ink-gray-7" :title="item.by">{{ item.by }}</span>
      </template>
    </ResourceList>
  </PageBody>
</template>
