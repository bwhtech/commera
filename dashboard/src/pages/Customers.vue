<script setup>
import { computed, watch } from 'vue'
import { parseFilters } from '@framework/ui/Filter'
import AppPageHeader from '../components/AppPageHeader.vue'
import StatusBadge from '../components/StatusBadge.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import { SORT_CHOICES, orderCountLine } from '../components/customer/customerView'
import { useResourceList } from '../data/useResourceList'
import { b2bEnabled } from '../data/boot'
import { money, shortDate, wholesaleStatus } from '../data/format'
import { __ } from '../data/translation'
import { customerRoute } from '../ia/routes'

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Repeat'), value: 'repeat' },
  { label: __('No orders yet'), value: 'no_orders', counted: true },
  { label: __('Wholesale'), value: 'b2b', wholesale: true },
  { label: __('Wholesale requests'), value: 'b2b_pending', counted: true, wholesale: true },
]

// What an empty tab says when nothing but the tab narrows the list.
const EMPTY_TABS = {
  repeat: { title: __('No repeat customers yet'), description: __('Customers with two or more paid orders show up here.') },
  no_orders: { title: __('Every customer has ordered'), description: __('Customers who have not ordered yet show up here.') },
  b2b: { title: __('No wholesale customers yet'), description: __('Approved wholesale customers show here.') },
  b2b_pending: { title: __('No wholesale requests'), description: __('New wholesale requests show here.') },
}

// Orders and Spent are figures the server works out per customer (customers.CUSTOMER_FILTER_FIELDS).
const FILTER_FIELDS = [
  { fieldname: 'city', label: __('City'), fieldtype: 'Data' },
  { fieldname: 'orders', label: __('Orders'), fieldtype: 'Int' },
  { fieldname: 'spent', label: __('Spent'), fieldtype: 'Currency' },
  { fieldname: 'creation', label: __('Customer since'), fieldtype: 'Date' },
]

const list = useResourceList({
  endpoint: 'customers.get_customers',
  rowsKey: 'customers',
  rowKey: 'id',
  tabs: (data) =>
    TABS.filter(({ value, wholesale }) => (data ? data.tabs.includes(value) : !wholesale || b2bEnabled.value)),
  emptyTabs: EMPTY_TABS,
  emptyMessages: {
    searchAll: (q) => __('No customers match "{0}"', [q]),
    searchInTab: (q, tabLabel) => __('No customers match "{0}" in {1}', [q, tabLabel]),
    filters: __('No customers match these filters'),
  },
  defaultSort: { key: 'since', direction: 'desc' },
  ascSortKeys: ['name'],
  quiet: true,
  filterFields: (data) =>
    FILTER_FIELDS.filter(({ fieldname }) => !data || data.filter_fields.includes(fieldname)),
  params: ({ tab, search, sort, page, pageSize, filters }) => ({
    tab,
    search: search || undefined,
    sort_by: sort.key,
    sort_order: sort.direction,
    start: (page - 1) * pageSize,
    page_length: pageSize,
    conditions: filters.length ? JSON.stringify(filters) : undefined,
  }),
})

const { request: customersRequest, tab, sort, filters, conditions, availableFilters } = list

const availableSorts = computed(() =>
  SORT_CHOICES.filter(({ key }) => !customersRequest.data || customersRequest.data.sort_fields.includes(key)),
)
const canSeeCity = computed(() => availableFilters.value.some(({ fieldname }) => fieldname === 'city'))
const canSeeOrders = computed(() => availableSorts.value.some(({ key }) => key === 'orders'))
const canSeeSpend = computed(() => availableSorts.value.some(({ key }) => key === 'spent'))

watch(() => customersRequest.data, (data) => {
  if (!data) return
  if (!data.tabs.includes(tab.value)) tab.value = 'all'
  if (!data.sort_fields.includes(sort.value.key)) sort.value = { key: 'since', direction: 'desc' }
  const visibleFilters = filters.value.filter(([field]) => data.filter_fields.includes(field))
  if (visibleFilters.length !== filters.value.length) {
    conditions.value = parseFilters(availableFilters.value, visibleFilters)
    filters.value = visibleFilters
  }
})

// Hide badges that only repeat the active tab filter.
function wholesaleBadge(item) {
  if (item.b2b_status === 'Pending' && tab.value !== 'b2b_pending') return wholesaleStatus('Pending')
  if (item.b2b_status === 'Approved' && tab.value !== 'b2b') return wholesaleStatus('Approved')
  return null
}

function customerSubline(item) {
  return [item.company_name, item.email].filter(Boolean).join(' · ')
}

// Permission-gated columns drop out whole, so the grid tracks and skeleton follow the server.
const columns = computed(() => {
  const spend = canSeeSpend.value
  return [
    {
      key: 'customer',
      label: __('Customer'),
      width: { base: 'minmax(0,1fr)', sm: 'minmax(12rem,1fr)', xl: 'minmax(14rem,2fr)' },
      sortKey: 'name',
    },
    {
      key: 'city',
      label: __('City'),
      width: { lg: '8rem', xl: 'minmax(8rem,1fr)' },
      hideBelow: 'lg',
      hidden: !canSeeCity.value,
    },
    {
      key: 'orders',
      label: __('Orders'),
      width: { base: 'auto', sm: '5rem' },
      hideBelow: spend ? 'sm' : undefined,
      align: 'end',
      sortKey: 'orders',
      tooltip: __('Every order except cancelled ones'),
      hidden: !canSeeOrders.value,
    },
    {
      key: 'spent',
      label: __('Spent'),
      width: { base: 'auto', sm: '8rem' },
      align: 'end',
      sortKey: 'spent',
      tooltip: __('Payments received, less refunds. Unpaid orders are excluded.'),
      hidden: !spend,
    },
    {
      key: 'last_order',
      label: __('Last order'),
      width: 'minmax(7rem,1fr)',
      hideBelow: 'xl',
      sortKey: 'last_order',
      headerClass: 'ps-6',
      cellClass: 'ps-6',
      hidden: !canSeeOrders.value,
    },
    {
      key: 'since',
      label: __('Customer since'),
      width: { lg: '9rem', xl: 'minmax(9rem,1fr)' },
      hideBelow: 'lg',
      sortKey: 'since',
      headerClass: 'ps-6',
      cellClass: 'ps-6',
    },
  ]
})
</script>

<template>
  <!-- No header actions: a customer record is created the moment a shopper checks out
       (commera/customers/party.py's _create_party_for_user), and there is no export endpoint. -->
  <AppPageHeader :title="__('Customers')" />

  <PageBody>
    <!-- Min widths keep the ScrollArea from squeezing the figure and date tracks together. -->
    <ResourceList
      :list="list"
      :columns="columns"
      row-key="id"
      :row-route="(item) => customerRoute(item.id)"
      list-class="lg:min-w-[48rem] xl:min-w-[58rem]"
      :search-placeholder="__('Search customers')"
      filter-doctype="Customer"
      :sort-choices="availableSorts"
      empty-icon="lucide-users"
      :empty-title="__('No customers yet')"
      :empty-description="__('Shoppers show up here once they check out.')"
      :search-all-label="__('Search all customers')"
    >
      <template #cell-customer="{ item }">
        <!-- No avatar: a customer has no photo, and an initial tells the merchant nothing. -->
        <div class="min-w-0">
          <div class="flex min-w-0 items-center gap-2">
            <p class="truncate text-base-medium text-ink-gray-8 rtl:text-right" dir="auto" :title="item.name">
              {{ item.name }}
            </p>
            <StatusBadge v-if="wholesaleBadge(item)" class="shrink-0" :status="wholesaleBadge(item)" />
          </div>
          <p v-if="customerSubline(item)" class="truncate text-sm text-ink-gray-6" dir="auto" :title="customerSubline(item)">
            {{ customerSubline(item) }}
          </p>
        </div>
      </template>

      <template #cell-city="{ item }">
        <span class="truncate text-base text-ink-gray-7" dir="auto">{{ item.city ?? '—' }}</span>
      </template>

      <template #cell-orders="{ item }">
        <span class="text-base text-ink-gray-7 tabular-nums">{{ item.orders }}</span>
      </template>

      <template #cell-spent="{ item }">
        <div class="w-full text-end">
          <p class="text-base text-ink-gray-8 tabular-nums">{{ money(item.spent) }}</p>
          <!-- On a phone the line under Spent says why ₹0 is ₹0, since Spent counts only money kept. -->
          <p class="text-sm text-ink-gray-6 tabular-nums sm:hidden">{{ orderCountLine(item) }}</p>
        </div>
      </template>

      <template #cell-last_order="{ item }">
        <span class="text-base text-ink-gray-7 tabular-nums">{{ item.last_order ? shortDate(item.last_order) : '—' }}</span>
      </template>

      <template #cell-since="{ item }">
        <span class="text-base text-ink-gray-6 tabular-nums">{{ shortDate(item.since) }}</span>
      </template>
    </ResourceList>
  </PageBody>
</template>
