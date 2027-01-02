<script setup>
import { computed } from 'vue'
import { usePageQuery } from '../utils/pageWidth'
import { Button, toast } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import StatusBadge from '../components/StatusBadge.vue'
import OrderPaymentStatus from '../components/order/OrderPaymentStatus.vue'
import { SORT_CHOICES } from '../components/order/orderView'
import { useAdminAction } from '../data/api'
import { useResourceList } from '../data/useResourceList'
import { printUrl } from '../data/erpnext'
import { moneyIn, shortDate } from '../data/format'
import { __ } from '../data/translation'
import { askConfirm } from '../utils/confirmDialog'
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
  closed: { title: __('No closed orders'), description: __('Delivered, returned, and cancelled orders show up here.') },
}

const FILTER_FIELDS = [
  { fieldname: 'transaction_date', label: __('Date'), fieldtype: 'Date' },
  { fieldname: 'customer', label: __('Customer'), fieldtype: 'Link', options: 'Customer' },
  { fieldname: 'grand_total', label: __('Total'), fieldtype: 'Currency' },
  { fieldname: 'custom_ecommerce_payment_mode', label: __('Payment method'), fieldtype: 'Link', options: 'Mode of Payment' },
]

const list = useResourceList({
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
  quiet: true,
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

const { request: ordersRequest, rows, tab, stage, selection, listView, endSelecting } = list

// Below lg the sidebar leaves under 500px, so rows stack under the order cell.
const isStacked = usePageQuery('(max-width: 1023.98px)')
const isWide = usePageQuery('(min-width: 1280px)')
// From xl every cell is one line, so a row needs no more than this.
const COMPACT_ROW_HEIGHT = 48

// Date and Units drop below xl; below lg the id, date and both states stack under the customer.
const columns = [
  { key: 'order', label: __('Order'), width: { base: 'minmax(0,1fr)', lg: '10.5rem', xl: '11rem' } },
  { key: 'date', label: __('Date'), width: '5.5rem', hideBelow: 'xl', sortKey: 'date' },
  {
    key: 'customer',
    label: __('Customer'),
    width: { lg: 'minmax(9rem,1fr)', xl: 'minmax(8rem,1.5fr)' },
    hideBelow: 'lg',
    sortKey: 'customer',
  },
  { key: 'payment', label: __('Payment'), width: { lg: '8rem', xl: 'minmax(9rem,1fr)' }, hideBelow: 'lg', cellClass: 'text-base' },
  { key: 'shipping', label: __('Shipping'), width: { lg: '9.5rem', xl: 'minmax(10rem,1fr)' }, hideBelow: 'lg' },
  { key: 'units', label: __('Units'), width: '4.5rem', hideBelow: 'xl', align: 'end' },
  { key: 'total', label: __('Total'), width: { base: 'auto', lg: '6rem', xl: '7rem' }, align: 'end', sortKey: 'total' },
]

const STAGES = [
  { id: '', label: __('All') },
  { id: 'confirm', label: __('Awaiting confirmation') },
  { id: 'pack', label: __('Confirmed') },
]

const selectedLabel = (count) => (count === 1 ? __('1 order selected') : __('{0} orders selected', [count]))

const fulfilAction = useAdminAction('orders.fulfil_order', { quiet: true })
const { running: bulkRunning, run: runBulk } = useBulkAction()

const selectedPickups = computed(() => {
  const ordersByName = new Map(rows.value.map((row) => [row.name, row]))
  return [...selection.value].filter((name) => ordersByName.get(name)?.is_store_pickup).length
})
const fulfilLabel = computed(() => {
  if (!selectedPickups.value) return __('Mark as shipped')
  return selectedPickups.value === selection.value.length
    ? __('Mark as ready for pickup')
    : __('Mark as shipped or ready')
})

// There is no bulk-fulfil endpoint (fulfil_order ships one order at a time), so it is one call
// per order, and a refusal is reported with the rest rather than stopping half way.
async function markShipped() {
  const ids = [...selection.value]
  if (!ids.length) return
  const hasPickups = selectedPickups.value > 0
  const confirmed = await askConfirm({
    title:
      ids.length === 1
        ? hasPickups
          ? __('Mark 1 order as ready for pickup?')
          : __('Mark 1 order as shipped?')
        : hasPickups
          ? __('Update {0} orders?', [ids.length])
          : __('Mark {0} orders as shipped?', [ids.length]),
    message: __(
      'Submits Delivery Notes, deducts stock in ERPNext, and sends customer notifications where shipping emails are on.',
    ),
    confirmLabel: fulfilLabel.value,
    cancelLabel: __('Cancel'),
  })
  if (!confirmed) return
  const view = listView.value
  await runBulk('Mark as shipped', ids, (name) => fulfilAction.submit({ sales_order: name }), {
    sentences: hasPickups
      ? {
          all: (count) => (count === 1 ? __('1 order updated') : __('{0} orders updated', [count])),
          some: (done, total, failed) => __('{0} of {1} orders updated. {2} failed', [done, total, failed]),
        }
      : {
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

  if (!deliveryNotes.length) {
    if (nothingToPrint.length) {
      toast.warning(__('Start packing or ship {0} before printing packing slips.', [nothingToPrint.join(', ')]))
    }
    return
  }

  // Named, not silently dropped — otherwise a mixed selection prints short and
  // the merchant packs one parcel fewer than they selected.
  if (nothingToPrint.length) {
    toast.warning(
      __('Skipped {0} (not packed yet). Printing packing slips for the rest.', [nothingToPrint.join(', ')]),
    )
  }

  window.open(printUrl('Delivery Note', deliveryNotes, 'Commera Packing Slip'), '_blank', 'noopener')
}
</script>

<template>
  <!-- No header actions: a shopper places their own order (the ownership rule in
       commera/orders/access.py), and there is no export endpoint. -->
  <AppPageHeader :title="__('Orders')" />

  <PageBody>
    <!-- Keep each `min-w` above its columns' sum or the customer track collapses. -->
    <ResourceList
      :list="list"
      :columns="columns"
      :row-route="(item) => orderRoute(item.name)"
      :row-height="isStacked ? null : isWide ? COMPACT_ROW_HEIGHT : ia.density"
      row-class="max-lg:py-3"
      list-class="lg:min-w-[45rem] xl:min-w-[55rem]"
      :search-placeholder="__('Search orders')"
      filter-doctype="Sales Order"
      :sort-choices="SORT_CHOICES"
      selectable
      :bulk-selected-label="selectedLabel"
      :bulk-empty-label="__('Select orders to act on them')"
      :bulk-busy="Boolean(bulkRunning)"
      :skeleton="{ lines: isStacked ? 3 : 1, rowClass: 'max-lg:py-3' }"
      empty-icon="lucide-shopping-bag"
      :empty-title="__('No orders yet')"
      :empty-description="__('Orders your customers place show up here.')"
      :empty-filtered-icon="list.empty.value.isSearched ? 'lucide-search-x' : 'lucide-inbox'"
      :search-all-label="__('Search all orders')"
    >
      <template #subtoolbar>
        <div v-if="tab === 'to_ship'" class="mt-2 flex flex-wrap gap-1" role="group" :aria-label="__('Shipping stage')">
          <Button
            v-for="choice in STAGES"
            :key="choice.id"
            :label="choice.label"
            :aria-pressed="stage === choice.id"
            :variant="stage === choice.id ? 'subtle' : 'ghost'"
            @click="stage = choice.id"
          />
        </div>
      </template>

      <template #bulk-actions>
        <Button :label="fulfilLabel" :loading="bulkRunning === 'Mark as shipped'" @click="markShipped" />
        <Button :label="__('Print packing slips')" @click="printDeliveryNotes" />
      </template>

      <template #cell-order="{ item }">
        <div class="min-w-0 lg:hidden">
          <p class="truncate text-base-medium text-ink-gray-8" dir="auto">{{ item.customer }}</p>
          <p class="truncate text-sm text-ink-gray-6 tabular-nums">
            {{ item.name }} · {{ shortDate(item.placed_on) }}
          </p>
          <div class="mt-1.5 flex flex-wrap items-center gap-1.5 text-sm">
            <OrderPaymentStatus :state="item.payment_state" />
            <StatusBadge :status="item.state.key" :label="item.state.label" />
          </div>
        </div>
        <div class="min-w-0 max-lg:hidden">
          <p class="truncate text-base-medium text-ink-gray-8 tabular-nums">{{ item.name }}</p>
          <p class="mt-0.5 truncate text-sm text-ink-gray-6 tabular-nums xl:hidden">{{ shortDate(item.placed_on) }}</p>
        </div>
      </template>

      <template #cell-date="{ item }">
        <span class="text-base text-ink-gray-7 tabular-nums">{{ shortDate(item.placed_on) }}</span>
      </template>

      <template #cell-customer="{ item }">
        <span class="truncate text-base text-ink-gray-8" dir="auto" :title="item.customer">{{ item.customer }}</span>
      </template>

      <template #cell-payment="{ item }">
        <OrderPaymentStatus :state="item.payment_state" />
      </template>

      <template #cell-shipping="{ item }">
        <StatusBadge :status="item.state.key" :label="item.state.label" />
      </template>

      <template #cell-units="{ item }">
        <span class="text-base text-ink-gray-7 tabular-nums">{{ item.item_count }}</span>
      </template>

      <template #cell-total="{ item }">
        <span
          class="text-base tabular-nums"
          :class="item.state.key === 'cancelled' ? 'text-ink-gray-5 line-through' : 'text-ink-gray-8'"
        >
          {{ moneyIn(item.total, item.currency) }}
        </span>
      </template>
    </ResourceList>
  </PageBody>
</template>
