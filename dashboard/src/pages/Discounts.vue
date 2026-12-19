<script setup>
import { ref } from 'vue'
import { Button } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import StatusBadge from '../components/StatusBadge.vue'
import DiscountTypeDialog from '../components/discounts/DiscountTypeDialog.vue'
import { DISCOUNT_TYPES, discountHeading, discountTypeLabel, statusKey, summaryLines } from '../data/discounts'
import { useResourceList } from '../data/useResourceList'
import { money } from '../data/format'
import { __ } from '../data/translation'
import { ia } from '../ia/store'
import { useCreateQuery } from '../utils/useCreateQuery'

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Active'), value: 'active', counted: true },
  { label: __('Scheduled'), value: 'scheduled', counted: true },
  { label: __('Used up'), value: 'used_up' },
  { label: __('Expired'), value: 'expired' },
]

const SORT_CHOICES = [
  { key: 'created', direction: 'desc', label: __('Newest') },
  { key: 'title', direction: 'asc', label: __('Title, A to Z') },
  { key: 'used', direction: 'desc', label: __('Most used') },
  { key: 'given', direction: 'desc', label: __('Most given') },
]

// The Filter shows translated labels; the server matches the stored English values.
const METHOD_LABELS = { Code: __('Code'), Automatic: __('Automatic') }
const SERVER_VALUES = {
  method: Object.fromEntries(Object.entries(METHOD_LABELS).map(([value, label]) => [label, value])),
  discount_type: Object.fromEntries(DISCOUNT_TYPES.map((type) => [type.label, type.value])),
}

const FILTER_FIELDS = [
  { fieldname: 'method', label: __('Method'), fieldtype: 'Select', options: Object.values(METHOD_LABELS).join('\n') },
  {
    fieldname: 'discount_type',
    label: __('Type'),
    fieldtype: 'Select',
    options: DISCOUNT_TYPES.map((type) => type.label).join('\n'),
  },
  { fieldname: 'times_used', label: __('Used'), fieldtype: 'Int' },
  { fieldname: 'discount_given', label: __('Discount given'), fieldtype: 'Currency' },
]

function toServerConditions(filters) {
  return filters.map(([fieldname, operator, value]) => {
    const valueFor = SERVER_VALUES[fieldname]
    if (!valueFor || operator === 'is') return [fieldname, operator, value]
    const toValue = (label) => valueFor[label] ?? label
    return [fieldname, operator, Array.isArray(value) ? value.map(toValue) : toValue(value)]
  })
}

// Phones keep the discount and its status; numbers sit right-aligned under their headers.
const columns = [
  {
    key: 'discount',
    label: __('Discount'),
    width: { base: 'minmax(0,1fr)', sm: 'minmax(14rem,1fr)' },
    sortKey: 'title',
  },
  { key: 'type', label: __('Type'), width: '9rem', hideBelow: 'sm' },
  { key: 'method', label: __('Method'), width: '7rem', hideBelow: 'lg' },
  { key: 'used', label: __('Used'), width: '6rem', hideBelow: 'sm', align: 'end', sortKey: 'used' },
  { key: 'given', label: __('Discount given'), width: '8.5rem', hideBelow: 'sm', align: 'end', sortKey: 'given' },
  {
    key: 'status',
    label: __('Status'),
    width: { base: 'auto', sm: '6.5rem' },
    headerClass: 'sm:ps-4',
    cellClass: 'sm:ps-4',
  },
]

const creating = ref(false)
useCreateQuery(() => (creating.value = true))

const list = useResourceList({
  endpoint: 'discounts.get_discounts',
  rowsKey: 'discounts',
  rowKey: 'name',
  tabs: TABS,
  emptyMessages: { filters: __('No discounts match') },
  defaultSort: { key: 'created', direction: 'desc' },
  ascSortKeys: ['title'],
  filterFields: FILTER_FIELDS,
  quiet: true,
  params: ({ tab, search, sort, page, pageSize, filters }) => ({
    tab,
    search: search || undefined,
    sort_by: sort.key,
    sort_order: sort.direction,
    conditions: filters.length ? JSON.stringify(toServerConditions(filters)) : undefined,
    start: (page - 1) * pageSize,
    page_length: pageSize,
  }),
})

const discountRoute = (item) => ({ name: 'DiscountDetail', params: { id: item.name } })

function usage(row) {
  return row.usage_limit ? `${row.times_used} / ${row.usage_limit}` : String(row.times_used)
}
</script>

<template>
  <AppPageHeader :title="__('Discounts')">
    <template #actions>
      <Button :label="__('Create discount')" variant="solid" theme="gray" icon-left="lucide-plus" @click="creating = true" />
    </template>
  </AppPageHeader>

  <PageBody>
    <!-- Min widths keep the 1fr discount track from collapsing under the fixed columns. -->
    <ResourceList
      :list="list"
      :columns="columns"
      :row-route="discountRoute"
      :row-height="Math.max(ia.density, 56)"
      list-class="sm:min-w-[46rem] lg:min-w-[54rem]"
      :search-placeholder="__('Search titles and codes')"
      filter-doctype="Commera Discount"
      :sort-choices="SORT_CHOICES"
      empty-icon="lucide-badge-percent"
      :empty-title="__('No discounts yet')"
      :empty-description="__('Create a code shoppers type at checkout, or a discount that applies on its own.')"
    >
      <template #cell-discount="{ item }">
        <div class="min-w-0">
          <p class="truncate text-base-medium text-ink-gray-8" dir="auto" :title="discountHeading(item)">
            {{ discountHeading(item) }}
          </p>
          <p class="truncate text-sm text-ink-gray-6">{{ summaryLines(item).slice(0, 2).join(' · ') }}</p>
        </div>
      </template>

      <template #cell-type="{ item }">
        <span class="truncate text-base text-ink-gray-7">{{ discountTypeLabel(item) }}</span>
      </template>

      <template #cell-method="{ item }">
        <span class="truncate text-base text-ink-gray-7">{{ METHOD_LABELS[item.method] ?? item.method }}</span>
      </template>

      <template #cell-used="{ item }">
        <span class="text-base tabular-nums text-ink-gray-7">{{ usage(item) }}</span>
      </template>

      <template #cell-given="{ item }">
        <span class="text-base tabular-nums text-ink-gray-7">{{ money(item.discount_given) }}</span>
      </template>

      <template #cell-status="{ item }">
        <StatusBadge :status="statusKey(item.status)" />
      </template>

      <template #empty-actions>
        <Button variant="subtle" theme="gray" :label="__('Create discount')" @click="creating = true" />
      </template>
    </ResourceList>
  </PageBody>

  <DiscountTypeDialog v-model:open="creating" />
</template>
