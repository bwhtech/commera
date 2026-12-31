<script setup>
import { computed } from 'vue'
import { Button, dialog, toast } from 'frappe-ui'
import { ListCell, ListRow } from 'frappe-ui/list'
import AppPageHeader from '../components/AppPageHeader.vue'
import EditableValue from '../components/EditableValue.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import ResponsiveButton from '../components/ResponsiveButton.vue'
import Thumb from '../components/Thumb.vue'
import { useAdminAction, newRequestKey } from '../data/api'
import { useCollections } from '../data/collections'
import { errorMessage } from '../data/errors'
import { stockTone } from '../data/format'
import { __ } from '../data/translation'
import { useResourceList } from '../data/useResourceList'
import { ia } from '../ia/store'
import { productRoute } from '../ia/routes'
import { collectionKeys, labelsToKeys } from '../utils/conditionKeys'

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Low stock'), value: 'low', counted: true },
  { label: __('Out of stock'), value: 'out', counted: true },
  { label: __('In stock'), value: 'in_stock' },
]

const EMPTY_TABS = {
  low: { title: __('Nothing is running low'), description: __('Sizes at or under their low stock level show up here.') },
  out: { title: __('Nothing is out of stock'), description: __('Sizes with no stock left show up here.') },
  in_stock: { title: __('Nothing is in stock yet'), description: __('Sizes above their low stock level show up here.') },
}

const SORT_CHOICES = [
  { key: 'stock', direction: 'asc', label: __('Stock, low to high') },
  { key: 'stock', direction: 'desc', label: __('Stock, high to low') },
  { key: 'available', direction: 'asc', label: __('Available, low to high') },
  { key: 'product', direction: 'asc', label: __('Product, A to Z') },
  { key: 'sku', direction: 'asc', label: __('SKU, A to Z') },
]

const { collectionOptions, load: loadCollections } = useCollections()
loadCollections()

// Collection, stock and available are server-side figures, not Item fields the Filter could read.
const fields = computed(() => [
  {
    fieldname: 'collection',
    label: __('Collection'),
    fieldtype: 'Select',
    options: collectionOptions.value.map((option) => option.label).join('\n'),
  },
  { fieldname: 'stock', label: __('On hand'), fieldtype: 'Int' },
  { fieldname: 'available', label: __('Available'), fieldtype: 'Int' },
])

const list = useResourceList({
  endpoint: 'inventory.get_inventory',
  rowsKey: 'rows',
  rowKey: 'item_code',
  tabs: TABS,
  emptyTabs: EMPTY_TABS,
  defaultSort: { key: 'stock', direction: 'asc' },
  ascSortKeys: ['stock', 'available', 'committed', 'product', 'sku'],
  filterFields: fields,
  quiet: true,
  params: ({ tab, search, sort, page, pageSize, filters }) => ({
    availability: tab === 'all' ? undefined : tab,
    search: search || undefined,
    sort_by: sort.key,
    sort_order: sort.direction,
    conditions: filters.length
      ? JSON.stringify(labelsToKeys(filters, { collection: collectionKeys(collectionOptions.value) }))
      : undefined,
    start: (page - 1) * pageSize,
    page_length: pageSize,
  }),
})

const columns = [
  { key: 'product', label: __('Product'), width: { base: 'minmax(0,1fr)', sm: 'minmax(14rem,1fr)' }, sortKey: 'product' },
  { key: 'sku', label: __('SKU'), width: '10rem', hideBelow: 'lg', sortKey: 'sku' },
  { key: 'committed', label: __('Committed'), width: '6.5rem', hideBelow: 'sm', align: 'end', sortKey: 'committed' },
  { key: 'available', label: __('Available'), width: '6.5rem', hideBelow: 'sm', align: 'end', sortKey: 'available' },
  { key: 'stock', label: __('On hand'), width: { base: 'auto', sm: '7rem' }, align: 'end', sortKey: 'stock' },
]

const availableStock = (item) => item.stock - item.committed
const availableTone = (item) => stockTone(availableStock(item), item.low_stock_level) || 'text-ink-gray-7'
const optionLine = (item) => [item.option, item.size].filter(Boolean).join(' · ')
const sizeName = (item) => [item.product, optionLine(item)].filter(Boolean).join(' · ')
const rowRoute = (item) => (item.product_name ? productRoute(item.product_name) : null)
const selectedLabel = (count) => (count === 1 ? __('1 line selected') : __('{0} lines selected', [count]))

const stockAction = useAdminAction('inventory.set_stock', { quiet: true })

// Resolves to '' once saved, or the refusal (such as stock changed meanwhile) for the popover to show.
async function saveStock(item, quantity) {
  if (quantity === null || quantity < 0) return __('Enter 0 or more.')
  try {
    await stockAction.submit({
      counts: [{ item_code: item.item_code, quantity, expected_quantity: item.stock }],
    })
  } catch (refusal) {
    list.reload()
    return errorMessage(refusal)
  }
  toast.success(__('Stock updated'))
  list.reload()
  return ''
}

const receiveAction = useAdminAction('inventory.receive_stock', { quiet: true })

function addStock() {
  const itemCodes = [...list.selection.value]
  if (!itemCodes.length) return
  const view = list.listView.value
  const requestKey = newRequestKey()

  dialog.prompt({
    title: itemCodes.length === 1 ? __('Add stock to 1 line') : __('Add stock to {0} lines', [itemCodes.length]),
    message: __("Adds this quantity to each selected item. To set an exact count, click an item's On hand number in the table."),
    fields: [{ name: 'value', label: __('Quantity to add'), type: 'number', required: true }],
    confirmLabel: __('Add stock'),
    cancelLabel: __('Cancel'),
    onConfirm: async ({ values }) => {
      // An error keeps the dialog open, so a zero or negative quantity is answered, not dropped.
      const qty = Number(values.value) || 0
      if (qty <= 0) throw new Error(__('Enter a quantity above zero.'))

      // A failure stays in the dialog, so a retry resends the same key and cannot book twice.
      try {
        await receiveAction.submit({
          received_quantities: Object.fromEntries(itemCodes.map((code) => [code, qty])),
          request_key: requestKey,
        })
      } catch (error) {
        throw new Error(errorMessage(error))
      }

      if (view === list.listView.value) list.endSelecting()
      toast.success(
        itemCodes.length === 1
          ? __('Added {0} to 1 item', [qty])
          : __('Added {0} to each of {1} items', [qty, itemCodes.length]),
      )
      list.reload()
    },
  })
}
</script>

<template>
  <AppPageHeader :title="__('Stock')">
    <template #actions>
      <!-- A real destination, so it stays reachable on a phone rather than dropping out. -->
      <ResponsiveButton :label="__('Adjustments')" icon="lucide-history" route="/inventory/adjustments" />
      <Button
        :label="__('Select items to add stock')"
        icon-left="lucide-plus"
        variant="solid"
        theme="gray"
        @click="list.selecting.value = true"
      />
    </template>
  </AppPageHeader>

  <PageBody>
    <ResourceList
      :list="list"
      :columns="columns"
      row-key="item_code"
      :row-route="rowRoute"
      :row-height="{ desktop: Math.max(ia.density, 44) }"
      list-class="sm:min-w-[36rem] lg:min-w-[46rem]"
      :search-placeholder="__('Search SKU or product')"
      filter-doctype="Item"
      :sort-choices="SORT_CHOICES"
      selectable
      :bulk-selected-label="selectedLabel"
      :bulk-empty-label="__('Select lines to act on them')"
      :bulk-busy="receiveAction.loading"
      :skeleton="{ thumb: 'size-7', lines: 2 }"
      empty-icon="lucide-boxes"
      :empty-title="__('No stock yet')"
      :search-all-label="__('Search all stock')"
    >
      <template #bulk-actions>
        <Button :label="__('Add stock')" :loading="receiveAction.loading" @click="addStock" />
      </template>

      <template #row="{ item, keyboardRow }">
        <!-- A row link can hold no control, so one stretched link sits under the z-10 stock cell. -->
        <ListRow
          :value="item.item_code"
          :data-keyboard-row="keyboardRow"
          class="relative max-sm:py-2.5"
          :class="{
            'transition-colors duration-150 active:bg-surface-gray-2 sm:rounded-5 sm:hover:bg-surface-gray-1':
              !list.selecting.value && item.product_name,
          }"
        >
          <RouterLink
            v-if="!list.selecting.value && item.product_name"
            :to="productRoute(item.product_name)"
            :aria-label="sizeName(item)"
            class="absolute inset-0 focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ink-gray-8 sm:rounded-5"
          />
          <ListCell>
            <div class="flex min-w-0 items-center gap-2.5">
              <Thumb :image="item.image" size="size-7" />
              <div class="min-w-0">
                <p class="truncate text-base-medium text-ink-gray-8" dir="auto" :title="item.product">
                  {{ item.product }}
                </p>
                <!-- Phones hide the Available column, so the count rides on the subline. -->
                <p class="flex min-w-0 items-center text-sm text-ink-gray-6">
                  <span class="truncate" dir="auto">{{ optionLine(item) }}</span>
                  <span class="shrink-0 tabular-nums sm:hidden" :class="availableTone(item)">
                    &nbsp;· {{ __('{0} available', [availableStock(item)]) }}
                  </span>
                </p>
              </div>
            </div>
          </ListCell>
          <ListCell class="max-lg:hidden">
            <span class="truncate text-base text-ink-gray-7">{{ item.item_code }}</span>
          </ListCell>
          <ListCell class="justify-end text-end max-sm:hidden">
            <span class="text-base text-ink-gray-7 tabular-nums">{{ item.committed }}</span>
          </ListCell>
          <ListCell class="justify-end text-end max-sm:hidden">
            <span class="text-base tabular-nums" :class="availableTone(item)">{{ availableStock(item) }}</span>
          </ListCell>
          <ListCell class="relative z-10 justify-end text-end">
            <EditableValue
              align="end"
              :model-value="item.stock"
              :readonly="list.selecting.value"
              :label="__('On hand')"
              :trigger-label="__('Edit stock of {0}', [sizeName(item)])"
              :submit="(quantity) => saveStock(item, quantity)"
            />
          </ListCell>
        </ListRow>
      </template>
    </ResourceList>
  </PageBody>
</template>
