<script setup>
import { computed, ref, watch } from 'vue'
import { Button, ScrollArea, toast } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListHeaderCellSort, ListRow, ListRows } from 'frappe-ui/list'
import { Filter, serializeFilters } from '@framework/ui/Filter'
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
import { useAdminRead, useAdminAction } from '../data/api'
import { printUrl } from '../data/erpnext'
import { money, shortDate } from '../data/format'
import { __ } from '../data/translation'
import { useIsMobile } from '../utils/useIsMobile'
import { useBulkAction } from '../utils/useBulkAction'
import { ia } from '../ia/store'
import { orderRoute } from '../ia/routes'

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Unfulfilled'), value: 'unfulfilled' },
  { label: __('Unpaid'), value: 'unpaid' },
  { label: __('Open'), value: 'open' },
  { label: __('Closed'), value: 'closed' },
]

const tab = ref('all')
const query = ref('')
const selecting = ref(false)
const selection = ref([])

function endSelecting() {
  selecting.value = false
  selection.value = []
}

const sort = ref({ key: 'date', direction: 'desc' })
const page = ref(1)
const pageSize = ref(20)
const search = ref('')

// The fields the Filter offers, in the words the list uses.
const FILTER_FIELDS = [
  { fieldname: 'transaction_date', label: __('Date'), fieldtype: 'Date' },
  { fieldname: 'customer', label: __('Customer'), fieldtype: 'Link', options: 'Customer' },
  { fieldname: 'grand_total', label: __('Total'), fieldtype: 'Currency' },
  { fieldname: 'custom_ecommerce_payment_mode', label: __('Payment method'), fieldtype: 'Link', options: 'Mode of Payment' },
]
const conditions = ref([])
const wireConditions = computed(() => serializeFilters(conditions.value))

const ordersRequest = useAdminRead('orders.get_orders', {
  params: () => ({
    status: tab.value === 'all' ? undefined : tab.value,
    search: search.value || undefined,
    start: (page.value - 1) * pageSize.value,
    page_length: pageSize.value,
    sort_by: sort.value.key,
    sort_order: sort.value.direction,
    conditions: wireConditions.value.length ? JSON.stringify(wireConditions.value) : undefined,
  }),
  refetch: true,
})

// A search sent while the list is still loading aborts that read, and frappe-ui logs the abort as a
// console error. So the newest text waits for the running read to settle.
watch(query, (value) => {
  if (!ordersRequest.loading) search.value = value
})
watch(
  () => ordersRequest.loading,
  (loading) => {
    if (!loading) search.value = query.value
  },
)

// A filter changes what page one is, so it sends you back to it.
watch([query, tab, wireConditions, sort], () => (page.value = 1))

// Bumped when the list changes under a bulk run, so the run does not restore a selection from the old list.
let listView = 0

// A selection only means the rows on screen: an action on orders the merchant can no longer see
// is a surprise, and printing reads each order's delivery notes off the loaded page.
watch([query, tab, page, pageSize, wireConditions, sort], () => {
  listView += 1
  selection.value = []
})

const total = computed(() => ordersRequest.data?.total ?? 0)

const rows = computed(() => ordersRequest.data?.orders ?? [])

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
const isFiltered = computed(() => Boolean(query.value) || tab.value !== 'all' || wireConditions.value.length > 0)

function toggleSort(key) {
  sort.value =
    sort.value.key === key
      ? { key, direction: sort.value.direction === 'asc' ? 'desc' : 'asc' }
      : { key, direction: key === 'customer' ? 'asc' : 'desc' }
}

const directionFor = (key) => (sort.value.key === key ? sort.value.direction : null)

const isMobile = useIsMobile()

// Below `sm` the List overrides itself to two tracks and the four middle cells hide, so a
// six-cell skeleton row would spill into an implicit second grid row and draw at double
// height. Recheck this if the max-sm column override or any `max-sm:hidden` cell changes.
const skeletonColumns = computed(() => (isMobile.value ? 2 : 6))

const fulfilAction = useAdminAction('orders.fulfil_order', { quiet: true })
const { running: bulkRunning, run: runBulk } = useBulkAction()

// There is no bulk-fulfil endpoint (fulfil_order ships one order at a time), so it is one call
// per order, and a refusal is reported with the rest rather than stopping half way.
async function markFulfilled() {
  const view = listView
  await runBulk('Mark fulfilled', [...selection.value], (name) => fulfilAction.submit({ sales_order: name }), {
    sentences: {
      all: (count) => (count === 1 ? __('1 order marked fulfilled') : __('{0} orders marked fulfilled', [count])),
      some: (done, total, failed) => __('{0} of {1} orders marked fulfilled. {2} failed', [done, total, failed]),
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

// A packing slip is the Delivery Note, not the invoice: a prepaid order is
// invoiced at payment time, long before anything is packed, so an order can be
// fully invoiced and still have nothing to pack.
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
      <ListTabs v-model="tab" :options="TABS" />
      <SearchInput
        v-model="query"
        class="min-w-0 flex-1 basis-40 sm:ms-auto sm:w-56 sm:flex-none sm:basis-auto"
        :placeholder="__('Search orders')"
      />
      <Filter v-model="conditions" doctype="Sales Order" :fields="FILTER_FIELDS" />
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
      <Button :label="__('Mark fulfilled')" :loading="bulkRunning === 'Mark fulfilled'" @click="markFulfilled" />
      <Button :label="__('Print packing slips')" @click="printDeliveryNotes" />
    </BulkBar>

    <ScrollArea orientation="horizontal" class="mt-3">
      <!-- 54rem is the width the six columns need; a phone gets two of them instead, because
           a scroll the reader cannot see reads as a rendering fault rather than as more table.
           An order is its name and what it came to: the total. Do not lower the `min-w` —
           below the columns' own sum the 1fr track collapses to zero and the first cell
           disappears. -->
      <List
      v-model:selection="selection"
      class="sm:min-w-[54rem]"
      :selectable="selecting"
      :row-height="ia.density"
      :columns="{ base: ['minmax(0,1fr)', 'auto'], sm: ['1fr', '7rem', '9rem', '9rem', '6rem', '7rem'] }"
    >
      <ListHeader>
        <ListHeaderCellSort :direction="directionFor('customer')" @click="toggleSort('customer')">
          {{ __('Order') }}
        </ListHeaderCellSort>
        <ListHeaderCellSort
          class="max-sm:hidden"
          :direction="directionFor('date')"
          @click="toggleSort('date')"
        >
          {{ __('Date') }}
        </ListHeaderCellSort>
        <ListHeaderCell class="max-sm:hidden">{{ __('Payment') }}</ListHeaderCell>
        <ListHeaderCell class="max-sm:hidden">{{ __('Fulfilment') }}</ListHeaderCell>
        <ListHeaderCell class="max-sm:hidden">{{ __('Items') }}</ListHeaderCell>
        <ListHeaderCellSort align="end" :direction="directionFor('total')" @click="toggleSort('total')">
          {{ __('Total') }}
        </ListHeaderCellSort>
      </ListHeader>

      <!-- `loading` flips on every param change and the request keeps the previous
           `data`, so guarding on it alone would blank a loaded table on each sort
           toggle, keystroke and page change. The skeleton means first load only. -->
      <ListSkeleton v-if="ordersRequest.loading && !rows.length" :columns="skeletonColumns" />

      <ListRows v-else :items="rows" row-key="name" v-slot="{ item }">
        <ListRow :route="orderRoute(item.name)" :value="item.name">
          <ListCell>
            <div class="min-w-0">
              <p class="truncate text-base text-ink-gray-8">{{ item.customer }}</p>
              <p class="truncate text-sm text-ink-gray-4 tabular-nums">{{ item.name }}</p>
            </div>
          </ListCell>
          <ListCell class="max-sm:hidden">
            <span class="text-base text-ink-gray-5">{{ shortDate(item.placed_on) }}</span>
          </ListCell>
          <ListCell class="max-sm:hidden">
            <StatusBadge :status="item.payment_state.key" :label="item.payment_state.label" />
          </ListCell>
          <ListCell class="max-sm:hidden">
            <StatusBadge :status="item.state.key" :label="item.state.label" />
          </ListCell>
          <ListCell class="max-sm:hidden">
            <span class="text-base text-ink-gray-7 tabular-nums">{{ item.item_count }}</span>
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
      :filtered="isFiltered"
      :filtered-title="__('No orders here')"
    />
  </PageBody>
</template>

