<script setup>
import { computed } from 'vue'
import { usePageQuery } from '../utils/pageWidth'
import { Button, ScrollArea, toast } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListHeaderCellSort, ListRow, ListRows } from 'frappe-ui/list'
import { Filter } from '@framework/ui/Filter'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResponsiveButton from '../components/ResponsiveButton.vue'
import ListTabs from '../components/ListTabs.vue'
import ListPagination from '../components/ListPagination.vue'
import StatusBadge from '../components/StatusBadge.vue'
import EmptyState from '../components/EmptyState.vue'
import ListSkeleton from '../components/ListSkeleton.vue'
import BulkBar from '../components/BulkBar.vue'
import SearchInput from '../components/SearchInput.vue'
import FilterChips from '../components/list/FilterChips.vue'
import ListSortButton from '../components/list/ListSortButton.vue'
import ListToolbar from '../components/list/ListToolbar.vue'
import OrderPaymentStatus from '../components/order/OrderPaymentStatus.vue'
import { SORT_CHOICES } from '../components/order/orderView'
import { useAdminAction } from '../data/api'
import { useResourceList } from '../data/useResourceList'
import { printUrl } from '../data/erpnext'
import { money, shortDate } from '../data/format'
import { __ } from '../data/translation'
import { useBulkAction } from '../utils/useBulkAction'
import { ia } from '../ia/store'
import { orderRoute } from '../ia/routes'

// Each tab is a server-side rule (orders.build_order_tab): every order is in All and in exactly one other.
const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('To ship'), value: 'to_ship', counted: true },
  { label: __('Unpaid'), value: 'unpaid', counted: true },
  { label: __('Shipped'), value: 'shipped' },
  { label: __('Closed'), value: 'closed' },
]

// What an empty tab says when nothing but the tab narrows the list.
const EMPTY_TABS = {
  to_ship: { title: __('Nothing to ship'), description: __('Orders waiting to be packed and sent show up here.') },
  unpaid: { title: __('No unpaid orders'), description: __('Orders waiting for their payment show up here.') },
  shipped: { title: __('Nothing on its way'), description: __('Orders that have left your store show up here.') },
  closed: { title: __('No closed orders'), description: __('Delivered, returned and cancelled orders show up here.') },
}

const FILTER_FIELDS = [
  { fieldname: 'transaction_date', label: __('Date'), fieldtype: 'Date' },
  { fieldname: 'customer', label: __('Customer'), fieldtype: 'Link', options: 'Customer' },
  { fieldname: 'grand_total', label: __('Total'), fieldtype: 'Currency' },
  { fieldname: 'custom_ecommerce_payment_mode', label: __('Payment method'), fieldtype: 'Link', options: 'Mode of Payment' },
]

const {
  request: ordersRequest,
  rows,
  total,
  tab,
  stage,
  query,
  sort,
  page,
  pageSize,
  conditions,
  tabs,
  selecting,
  selection,
  listView,
  endSelecting,
  empty,
  clearFilters,
  toggleSort,
  directionFor,
} = useResourceList({
  endpoint: 'orders.get_orders',
  rowsKey: 'orders',
  tabs: TABS,
  emptyTabs: EMPTY_TABS,
  emptyMessages: {
    searchAll: (q) => __('No orders match "{0}"', [q]),
    searchInTab: (q, tabLabel) => __('No orders match "{0}" in {1}', [q, tabLabel]),
    filters: __('No orders match these filters'),
  },
  defaultSort: { key: 'date', direction: 'desc' },
  ascSortKeys: ['customer'],
  filterFields: FILTER_FIELDS,
  extraQuery: { stage: '' },
  params: ({ tab, stage, search, sort, page, pageSize, filters }) => ({
    stage: tab === 'to_ship' && stage ? stage : undefined,
    status: tab === 'all' ? undefined : tab,
    search: search || undefined,
    start: (page - 1) * pageSize,
    page_length: pageSize,
    sort_by: sort.key,
    sort_order: sort.direction,
    conditions: filters.length ? JSON.stringify(filters) : undefined,
  }),
})


// Below lg the sidebar leaves under 500px, so rows stack; the skeleton draws the cells that are shown.
const isStacked = usePageQuery('(max-width: 1023.98px)')
const isWide = usePageQuery('(min-width: 1280px)')
// From xl every cell is one line, so a row needs no more than this.
const COMPACT_ROW_HEIGHT = 48
const skeletonColumns = computed(() => {
  if (isStacked.value) return 2
  return isWide.value ? 7 : 5
})

const fulfilAction = useAdminAction('orders.fulfil_order', { quiet: true })
const { running: bulkRunning, run: runBulk } = useBulkAction()

// There is no bulk-fulfil endpoint (fulfil_order ships one order at a time), so it is one call
// per order, and a refusal is reported with the rest rather than stopping half way.
async function markShipped() {
  const view = listView.value
  await runBulk('Mark as shipped', [...selection.value], (name) => fulfilAction.submit({ sales_order: name }), {
    sentences: {
      all: (count) => (count === 1 ? __('1 order marked as shipped') : __('{0} orders marked as shipped', [count])),
      some: (done, total, failed) => __('{0} of {1} orders marked as shipped. {2} failed', [done, total, failed]),
    },
    after: ({ failed }) => {
      if (view === listView.value) {
        selection.value = failed.map(({ item }) => item)
        if (!failed.length) endSelecting()
      }
      return ordersRequest.reload()
    },
  })
}

// A packing slip is the Delivery Note, not the invoice: a prepaid order is invoiced at payment,
// long before anything is packed.
function printDeliveryNotes() {
  const ordersByName = new Map(rows.value.map((row) => [row.name, row]))
  const deliveryNotes = []
  const nothingToPrint = []

  for (const name of selection.value) {
    const deliveries = ordersByName.get(name)?.deliveries ?? []
    if (deliveries.length) deliveryNotes.push(...deliveries)
    else nothingToPrint.push(name)
  }

  // Named, not silently dropped — otherwise a mixed selection prints short and
  // the merchant packs one parcel fewer than they selected.
  if (nothingToPrint.length) {
    toast.warning(__('No packing slip yet for {0}, so there is nothing to print.', [nothingToPrint.join(', ')]))
  }
  if (!deliveryNotes.length) return

  window.open(printUrl('Delivery Note', deliveryNotes, 'Commera Packing Slip'), '_blank', 'noopener')
}
</script>

<template>
  <!-- No header actions: a shopper places their own order (the ownership rule in
       commera/utils.py), and there is no export endpoint. -->
  <AppPageHeader :title="__('Orders')" />

  <PageBody>
    <ListToolbar>
      <template #tabs>
        <ListTabs v-model="tab" :options="tabs" />
      </template>
      <template #search>
        <SearchInput v-model="query" :placeholder="__('Search orders')" />
      </template>
      <div class="max-w-full">
        <Filter v-model="conditions" doctype="Sales Order" :fields="FILTER_FIELDS" />
      </div>
      <ListSortButton v-model="sort" :choices="SORT_CHOICES" />
      <ResponsiveButton
        :label="selecting ? __('Cancel selection') : __('Select')"
        icon="lucide-list-checks"
        :variant="selecting ? 'solid' : 'subtle'"
        theme="gray"
        @click="selecting ? endSelecting() : (selecting = true)"
      />
    </ListToolbar>

    <div v-if="tab === 'to_ship'" class="mt-2 flex flex-wrap gap-1" role="group" :aria-label="__('Shipping stage')">
      <Button
        v-for="choice in [{ id: '', label: __('All') }, { id: 'confirm', label: __('Awaiting confirmation') }, { id: 'pack', label: __('Confirmed') }]"
        :key="choice.id"
        :label="choice.label"
        :aria-pressed="stage === choice.id"
        :variant="stage === choice.id ? 'subtle' : 'ghost'"
        @click="stage = choice.id"
      />
    </div>
    <FilterChips v-model="conditions" :fields="FILTER_FIELDS" :clearable="rows.length > 0" />

    <BulkBar
      v-if="selecting"
      :count="selection.length"
      :selected-label="selection.length === 1 ? __('1 order selected') : __('{0} orders selected', [selection.length])"
      :empty-label="__('Select orders to act on them')"
      :busy="Boolean(bulkRunning)"
      @done="endSelecting"
    >
      <Button :label="__('Mark as shipped')" :loading="bulkRunning === 'Mark as shipped'" @click="markShipped" />
      <Button :label="__('Print packing slips')" @click="printDeliveryNotes" />
    </BulkBar>

    <!-- An empty result keeps no header row floating above the empty state. -->
    <ScrollArea v-if="ordersRequest.loading || rows.length" v-scroll-fade orientation="horizontal" class="mt-3">
      <!-- Date and Units drop below xl; below lg the id, date and both states stack under the
           customer. Keep each `min-w` above its columns' sum or the customer track collapses. -->
      <List
        v-model:selection="selection"
        class="list-row-px-3 lg:min-w-[45rem] xl:min-w-[55rem]"
        :selectable="selecting"
        :row-height="isStacked ? undefined : isWide ? COMPACT_ROW_HEIGHT : ia.density"
        :columns="{
          base: ['minmax(0,1fr)', 'auto'],
          lg: ['10.5rem', 'minmax(9rem,1fr)', '8rem', '9.5rem', '6rem'],
          xl: ['11rem', '5.5rem', 'minmax(8rem,1.5fr)', 'minmax(9rem,1fr)', 'minmax(10rem,1fr)', '4.5rem', '7rem'],
        }"
      >
        <!-- gray-6: frappe-ui's gray-5 header is 4.18:1, under AA for 13px text. -->
        <ListHeader class="text-ink-gray-6">
          <ListHeaderCell>{{ __('Order') }}</ListHeaderCell>
          <ListHeaderCellSort class="max-xl:hidden" :direction="directionFor('date')" @click="toggleSort('date')">
            {{ __('Date') }}
          </ListHeaderCellSort>
          <ListHeaderCellSort
            class="max-lg:hidden"
            :direction="directionFor('customer')"
            @click="toggleSort('customer')"
          >
            {{ __('Customer') }}
          </ListHeaderCellSort>
          <ListHeaderCell class="max-lg:hidden">{{ __('Payment') }}</ListHeaderCell>
          <ListHeaderCell class="max-lg:hidden">{{ __('Shipping') }}</ListHeaderCell>
          <ListHeaderCell class="justify-end max-xl:hidden">{{ __('Units') }}</ListHeaderCell>
          <ListHeaderCellSort align="end" :direction="directionFor('total')" @click="toggleSort('total')">
            {{ __('Total') }}
          </ListHeaderCellSort>
        </ListHeader>

        <!-- `loading` flips on every param change while the request keeps its `data`, so the
             skeleton means first load only; otherwise each sort or page change would blank the table. -->
        <ListSkeleton
          v-if="ordersRequest.loading && !rows.length"
          :columns="skeletonColumns"
          :lines="isStacked ? 3 : 1"
          row-class="max-lg:py-3"
        />

        <ListRows v-else :items="rows" row-key="name" v-slot="{ item }">
          <ListRow class="max-lg:py-3" :route="orderRoute(item.name)" :value="item.name">
            <ListCell>
              <div class="min-w-0 lg:hidden">
                <p class="truncate text-base text-ink-gray-8">{{ item.customer }}</p>
                <p class="truncate text-sm text-ink-gray-6 tabular-nums">
                  {{ item.name }} · {{ shortDate(item.placed_on) }}
                </p>
                <div class="mt-1.5 flex flex-wrap items-center gap-1.5 text-sm">
                  <OrderPaymentStatus :state="item.payment_state" />
                  <StatusBadge :status="item.state.key" :label="item.state.label" />
                </div>
              </div>
              <div class="min-w-0 max-lg:hidden">
                <p class="truncate text-base text-ink-gray-8 tabular-nums">{{ item.name }}</p>
                <p class="mt-0.5 truncate text-sm text-ink-gray-6 tabular-nums xl:hidden">{{ shortDate(item.placed_on) }}</p>
              </div>
            </ListCell>
            <ListCell class="max-xl:hidden">
              <span class="text-base text-ink-gray-7 tabular-nums">{{ shortDate(item.placed_on) }}</span>
            </ListCell>
            <ListCell class="max-lg:hidden">
              <span class="truncate text-base text-ink-gray-8" :title="item.customer">{{ item.customer }}</span>
            </ListCell>
            <ListCell class="text-base max-lg:hidden">
              <OrderPaymentStatus :state="item.payment_state" />
            </ListCell>
            <ListCell class="max-lg:hidden">
              <StatusBadge :status="item.state.key" :label="item.state.label" />
            </ListCell>
            <ListCell class="max-xl:hidden">
              <span class="w-full text-end text-base text-ink-gray-7 tabular-nums">{{ item.item_count }}</span>
            </ListCell>
            <ListCell>
              <span
                class="w-full text-end text-base tabular-nums"
                :class="item.state.key === 'cancelled' ? 'text-ink-gray-5 line-through' : 'text-ink-gray-8'"
              >
                {{ money(item.total) }}
              </span>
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
      v-if="!ordersRequest.loading && !rows.length"
      icon="lucide-shopping-bag"
      :title="__('No orders yet')"
      :description="__('Orders your customers place show up here.')"
      :filtered="empty.isFiltered"
      :filtered-icon="empty.isSearched ? 'lucide-search-x' : 'lucide-inbox'"
      :filtered-title="empty.title"
      :filtered-description="empty.description"
      :clearable="empty.clearable"
      :clear-label="empty.clearLabel"
      :clear-quiet="empty.clearQuiet"
      @clear="clearFilters"
    >
      <template v-if="empty.showSearchAll" #actions>
        <Button :label="__('Search all orders')" variant="subtle" theme="gray" @click="tab = 'all'" />
      </template>
    </EmptyState>
  </PageBody>
</template>
