<script setup>
import { computed, ref } from 'vue'
import { Button } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import StatusBadge from '../components/StatusBadge.vue'
import DiscountTypeDialog from '../components/discounts/DiscountTypeDialog.vue'
import { DISCOUNT_TYPES, discountHeading, discountTypeLabel, listFacts, listLine, statusKey } from '../data/discounts'
import { useResourceList } from '../data/useResourceList'
import { count, money } from '../data/format'
import { __ } from '../data/translation'
import { ia } from '../ia/store'
import { usePageQuery } from '../utils/pageWidth'
import { useCreateQuery } from '../utils/useCreateQuery'

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Active'), value: 'active', counted: true },
  { label: __('Scheduled'), value: 'scheduled', counted: true },
  { label: __('Used up'), value: 'used_up' },
  { label: __('Expired'), value: 'expired' },
  { label: __('Disabled'), value: 'disabled' },
]

// What an empty tab says when nothing but the tab narrows the list.
const EMPTY_TABS = {
  active: { title: __('No active discounts'), description: __('Discounts shoppers can use now show up here.') },
  scheduled: { title: __('Nothing scheduled'), description: __('Discounts with a later start date show up here.') },
  used_up: { title: __('Nothing used up'), description: __('Discounts that reached their limit or budget show up here.') },
  expired: { title: __('No expired discounts'), description: __('Discounts past their end date show up here.') },
  disabled: { title: __('No disabled discounts'), description: __('Discounts you deactivate show up here.') },
}

const SORT_CHOICES = [
  { key: 'created', direction: 'desc', label: __('Newest') },
  { key: 'title', direction: 'asc', label: __('Title, A to Z') },
  { key: 'used', direction: 'desc', label: __('Most used') },
  { key: 'given', direction: 'desc', label: __('Highest discount given') },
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

// Below lg only the discount and its status fit, and the row says its usage under the name.
const columns = [
  {
    key: 'discount',
    label: __('Discount'),
    width: { base: 'minmax(0,1fr)', lg: 'minmax(13rem,1fr)' },
    sortKey: 'title',
  },
  { key: 'type', label: __('Type'), width: '10.5rem', hideBelow: 'xl' },
  { key: 'method', label: __('Method'), width: '7rem', hideBelow: 'lg' },
  { key: 'used', label: __('Used'), width: '6rem', hideBelow: 'lg', align: 'end', sortKey: 'used' },
  { key: 'given', label: __('Discount given'), width: '8.5rem', hideBelow: 'lg', align: 'end', sortKey: 'given' },
  {
    key: 'status',
    label: __('Status'),
    width: { base: 'auto', sm: '6.5rem' },
    headerClass: 'sm:ps-4',
    cellClass: 'sm:ps-4',
  },
]

const isWide = usePageQuery('(min-width: 1024px)')
const creating = ref(false)
useCreateQuery(() => (creating.value = true))

const list = useResourceList({
  endpoint: 'discounts.get_discounts',
  rowsKey: 'discounts',
  rowKey: 'name',
  tabs: TABS,
  emptyTabs: EMPTY_TABS,
  emptyMessages: {
    searchAll: (q) => __('No discounts match "{0}"', [q]),
    searchInTab: (q, tabLabel) => __('No discounts match "{0}" in {1}', [q, tabLabel]),
    filters: __('No discounts match these filters'),
  },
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

const isFirstRun = computed(() => list.isEmpty.value && !list.empty.value.isFiltered)

const discountRoute = (item) => ({ name: 'DiscountDetail', params: { id: item.name } })

function usage(row) {
  return row.usage_limit ? `${count(row.times_used)} / ${count(row.usage_limit)}` : count(row.times_used)
}

// A search can find a discount by a code its row does not show, so the row says which.
const MATCH_LABELS = {
  replaced: __('Replaced code'),
  used: __('Used unique code'),
  unused: __('Unused unique code'),
}

// A narrow page has no Used and Method columns, so its row says both on a line of its own.
function narrowLine(row) {
  const used = row.times_used || row.usage_limit ? __('{0} used', [usage(row)]) : __('Not used yet')
  return `${used} · ${METHOD_LABELS[row.method] ?? row.method}`
}
</script>

<template>
  <AppPageHeader :title="__('Discounts')">
    <template #actions>
      <!-- A store with no discounts yet gets its one Create button in the middle of the page. -->
      <Button v-if="!isFirstRun" :label="__('Create discount')" variant="solid" theme="gray" icon-left="lucide-plus" @click="creating = true" />
    </template>
  </AppPageHeader>

  <PageBody>
    <!-- Min widths keep the 1fr discount track from collapsing under the fixed columns. -->
    <ResourceList
      :list="list"
      :columns="columns"
      :row-route="discountRoute"
      :row-height="isWide ? Math.max(ia.density, 56) : null"
      list-class="lg:min-w-[42.5rem] xl:min-w-[54rem]"
      row-class="max-lg:py-3"
      hide-header-on-mobile
      hide-toolbar-when-empty
      :skeleton="{ lines: isWide ? 2 : 3, rowClass: 'max-lg:py-3' }"
      :error-title="__('Could not load discounts')"
      :search-all-label="__('Search all discounts')"
      :search-placeholder="__('Search titles and codes')"
      filter-doctype="Commera Discount"
      :sort-choices="SORT_CHOICES"
      empty-icon="lucide-badge-percent"
      :empty-title="__('No discounts yet')"
      :empty-description="__('Give shoppers a code, or take money off automatically.')"
    >
      <template #cell-discount="{ item }">
        <div class="min-w-0">
          <p class="text-base-medium text-ink-gray-8 max-lg:line-clamp-2 lg:truncate" dir="auto" :title="discountHeading(item)">
            {{ discountHeading(item) }}
          </p>
          <!-- In place of the offer: a row has room for two lines, and this is what the search asked. -->
          <p v-if="item.matched_code" class="mt-0.5 truncate text-sm text-ink-gray-6" :title="item.matched_code.code">
            <!-- How it stands comes first, so a long code cannot push it out. -->
            {{ MATCH_LABELS[item.matched_code.state] }} · <bdi>{{ item.matched_code.code }}</bdi>
          </p>
          <p v-else class="mt-0.5 text-sm text-ink-gray-6 max-lg:line-clamp-2 lg:truncate" :title="listLine(item)">
            <!-- Each fact wraps as a whole, so a date is never split from its year. -->
            <template v-for="(fact, index) in listFacts(item)" :key="fact">
              <template v-if="index">{{ ' · ' }}</template><span class="max-lg:inline-block">{{ fact }}</span>
            </template>
          </p>
          <p class="mt-0.5 truncate text-sm tabular-nums text-ink-gray-6 lg:hidden">{{ narrowLine(item) }}</p>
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
        <Button variant="solid" theme="gray" icon-left="lucide-plus" :label="__('Create discount')" @click="creating = true" />
      </template>
    </ResourceList>
  </PageBody>

  <DiscountTypeDialog v-model:open="creating" />
</template>
