<script setup>
import { computed, ref, watch } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import { Button, ScrollArea, toast } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListHeaderCellSort, ListRow, ListRows } from 'frappe-ui/list'
import { Filter, parseFilters, serializeFilters } from '@framework/ui/Filter'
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
import OrderPaymentStatus from '../components/order/OrderPaymentStatus.vue'
import { labelTabs, nextSort } from '../components/order/orderView'
import { useAdminRead, useAdminAction } from '../data/api'
import { printUrl } from '../data/erpnext'
import { money, shortDate } from '../data/format'
import { __ } from '../data/translation'
import { useListQuery } from '../utils/useListQuery'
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

const { tab, search, sort, page, filters } = useListQuery({
  tab: 'all',
  search: '',
  sort: { key: 'date', direction: 'desc' },
  page: 1,
  filters: [],
})
const pageSize = ref(20)
const selecting = ref(false)
const selection = ref([])

function endSelecting() {
  selecting.value = false
  selection.value = []
}

// The URL keeps the Filter's wire rows; the control needs each row's field back to draw it.
const conditions = ref(parseFilters(FILTER_FIELDS, filters.value))
watch(
  conditions,
  (rows) => {
    const next = serializeFilters(rows)
    if (JSON.stringify(next) !== JSON.stringify(filters.value)) filters.value = next
  },
  { deep: true },
)

const ordersRequest = useAdminRead('orders.get_orders', {
  params: () => ({
    status: tab.value === 'all' ? undefined : tab.value,
    search: search.value || undefined,
    start: (page.value - 1) * pageSize.value,
    page_length: pageSize.value,
    sort_by: sort.value.key,
    sort_order: sort.value.direction,
    conditions: filters.value.length ? JSON.stringify(filters.value) : undefined,
  }),
  refetch: true,
})

// A filter changes what page one is, so it sends you back to it.
watch([search, tab, filters, sort], () => (page.value = 1), { deep: true })

// Bumped when the list changes under a bulk run, so the run does not restore a selection from the old list.
let listView = 0

// A selection only means the rows on screen: an action on orders the merchant can no longer see
// is a surprise, and printing reads each order's delivery notes off the loaded page.
watch(
  [search, tab, page, pageSize, filters, sort],
  () => {
    listView += 1
    selection.value = []
  },
  { deep: true },
)

const total = computed(() => ordersRequest.data?.total ?? 0)
const rows = computed(() => ordersRequest.data?.orders ?? [])

// The work queues carry their size, so the owner sees what is waiting without opening them.
const tabs = computed(() => labelTabs(TABS, ordersRequest.data?.tab_counts))

// A reload can move a selected row off this page (an archive, a new order): keep only the rows shown.
watch(
  () => ordersRequest.data,
  (data) => {
    if (!data) return
    const shown = new Set(rows.value.map((row) => row.name))
    const kept = selection.value.filter((name) => shown.has(name))
    if (kept.length !== selection.value.length) selection.value = kept
  },
)

// "Try a different filter" is a lie on a store that has never taken an order, which
// is the state this list is most often first seen in.
const isSearched = computed(() => Boolean(search.value) || filters.value.length > 0)
const isFiltered = computed(() => isSearched.value || tab.value !== 'all')
const emptyFiltered = computed(() => {
  if (!isSearched.value) return EMPTY_TABS[tab.value] ?? {}
  return {
    title: search.value ? __('No orders match "{0}"', [search.value]) : __('No orders match these filters'),
    description: __('Clear the filters to see every order.'),
  }
})

function clearFilters() {
  search.value = ''
  tab.value = 'all'
  conditions.value = []
}

const toggleSort = (key) => (sort.value = nextSort(sort.value, key))
const directionFor = (key) => (sort.value.key === key ? sort.value.direction : null)

// Below lg the sidebar leaves under 500px, so rows stack; the skeleton draws the cells that are shown.
const isStacked = useMediaQuery('(max-width: 1023.98px)')
const isWide = useMediaQuery('(min-width: 1280px)')
const skeletonColumns = computed(() => {
  if (isStacked.value) return 2
  return isWide.value ? 7 : 5
})

const fulfilAction = useAdminAction('orders.fulfil_order', { quiet: true })
const { running: bulkRunning, run: runBulk } = useBulkAction()

// There is no bulk-fulfil endpoint (fulfil_order ships one order at a time), so it is one call
// per order, and a refusal is reported with the rest rather than stopping half way.
async function markShipped() {
  const view = listView
  await runBulk('Mark as shipped', [...selection.value], (name) => fulfilAction.submit({ sales_order: name }), {
    sentences: {
      all: (count) => (count === 1 ? __('1 order marked as shipped') : __('{0} orders marked as shipped', [count])),
      some: (done, total, failed) => __('{0} of {1} orders marked as shipped. {2} failed', [done, total, failed]),
    },
    after: ({ failed }) => {
      if (view === listView) {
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
    <div class="flex flex-wrap items-center gap-2">
      <ListTabs v-model="tab" :options="tabs" />
      <SearchInput
        v-model="search"
        class="min-w-0 flex-1 basis-40 sm:ms-auto sm:w-56 sm:flex-none sm:basis-auto"
        :placeholder="__('Search orders')"
      />
      <div class="max-w-full">
        <Filter v-model="conditions" doctype="Sales Order" :fields="FILTER_FIELDS" />
      </div>
      <ResponsiveButton
        :label="selecting ? __('Cancel selection') : __('Select')"
        icon="lucide-list-checks"
        :variant="selecting ? 'solid' : 'subtle'"
        theme="gray"
        @click="selecting ? endSelecting() : (selecting = true)"
      />
    </div>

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
      <!-- Date and Items drop below xl; below lg the id, date and both states stack under the
           customer. Keep each `min-w` above its columns' sum or the customer track collapses. -->
      <List
        v-model:selection="selection"
        class="list-row-px-3 lg:min-w-[43rem] xl:min-w-[55rem]"
        :selectable="selecting"
        :row-height="isStacked ? undefined : ia.density"
        :columns="{
          base: ['minmax(0,1fr)', 'auto'],
          lg: ['11rem', 'minmax(7rem,1fr)', '8.5rem', '10rem', '6.5rem'],
          xl: ['11rem', '5.5rem', 'minmax(8rem,1fr)', '9rem', '10rem', '4.5rem', '7rem'],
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
          <ListHeaderCell class="justify-end max-xl:hidden">{{ __('Items') }}</ListHeaderCell>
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
              <span class="truncate text-base text-ink-gray-8 tabular-nums max-lg:hidden">{{ item.name }}</span>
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
              <span class="w-full text-end text-base text-ink-gray-8 tabular-nums">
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
      :filtered="isFiltered"
      :filtered-icon="isSearched ? 'lucide-search-x' : 'lucide-inbox'"
      :filtered-title="emptyFiltered.title"
      :filtered-description="emptyFiltered.description"
      :clearable="isSearched"
      @clear="clearFilters"
    />
  </PageBody>
</template>

<style>
/* The Filter popover is teleported, so this cannot be scoped. Its five-column grid needs ~560px: on a
   phone a condition stacks as Where/And, then field and operator, then value and remove. */
@media (max-width: 639.98px) {
  /* style.css sizes a phone list to its field; the Filter's field list hangs off a button, so it
     takes the room it needs instead of the button's width. */
  [role='listbox'][data-slot='content']:not([class*='combobox-trigger-width']) {
    max-width: calc(100vw - 2rem);
  }

  [data-slot='content']:has(.grid-cols-\[auto_auto_auto_auto_auto\]) {
    max-width: calc(100vw - 1.25rem);
  }

  [data-slot='content'] .grid-cols-\[auto_auto_auto_auto_auto\] {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto;
  }

  [data-slot='content'] .grid-cols-\[auto_auto_auto_auto_auto\] > :nth-child(5n + 1) {
    grid-column: 1 / -1;
    width: auto;
    text-align: start;
  }

  [data-slot='content'] .grid-cols-\[auto_auto_auto_auto_auto\] > :nth-child(5n + 4) {
    grid-column: 1 / span 2;
    width: auto;
  }

  [data-slot='content'] .grid-cols-\[auto_auto_auto_auto_auto\] > * {
    min-width: 0;
  }
}
</style>
