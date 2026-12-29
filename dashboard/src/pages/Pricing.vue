<script setup>
import { computed } from 'vue'
import { Button, dialog, toast } from 'frappe-ui'
import { ListCell, ListRow } from 'frappe-ui/list'
import AppPageHeader from '../components/AppPageHeader.vue'
import EditableValue from '../components/EditableValue.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import Thumb from '../components/Thumb.vue'
import { useAdminAction } from '../data/api'
import { useCollections } from '../data/collections'
import { errorMessage } from '../data/errors'
import { hasPrice, isPriceValid, priceFields, priceRates } from '../data/product'
import { __ } from '../data/translation'
import { useResourceList } from '../data/useResourceList'
import { ia } from '../ia/store'
import { productRoute } from '../ia/routes'
import { useBulkAction } from '../utils/useBulkAction'
import { collectionKeys, labelsToKeys } from '../utils/conditionKeys'

const SORT_CHOICES = [
  { key: 'updated', direction: 'desc', label: __('Last edited') },
  { key: 'title', direction: 'asc', label: __('Title, A to Z') },
  { key: 'price', direction: 'asc', label: __('Price, low to high') },
  { key: 'price', direction: 'desc', label: __('Price, high to low') },
  { key: 'discounted_price', direction: 'asc', label: __('Discounted price, low to high') },
]

const { collectionOptions, load: loadCollections } = useCollections()
loadCollections()

const fields = computed(() => [
  {
    fieldname: 'collection',
    label: __('Collection'),
    fieldtype: 'Select',
    options: collectionOptions.value.map((option) => option.label).join('\n'),
  },
])

const list = useResourceList({
  endpoint: 'catalog.get_pricing_rows',
  rowsKey: 'rows',
  rowKey: 'name',
  defaultSort: { key: 'updated', direction: 'desc' },
  ascSortKeys: ['title', 'price', 'discounted_price'],
  filterFields: fields,
  quiet: true,
  params: ({ search, sort, page, pageSize, filters }) => ({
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
  { key: 'item', label: __('Item'), width: { base: 'minmax(0,1fr)', sm: 'minmax(14rem,1fr)' }, sortKey: 'title' },
  { key: 'sku', label: __('SKU'), width: '10rem', hideBelow: 'lg' },
  { key: 'price', label: __('Price'), width: { base: 'auto', sm: '8rem' }, align: 'end', sortKey: 'price' },
  {
    key: 'discounted',
    label: __('Discounted price'),
    width: { base: 'auto', sm: '10rem' },
    align: 'end',
    sortKey: 'discounted_price',
  },
]

const selectedLabel = (count) => (count === 1 ? __('1 item selected') : __('{0} items selected', [count]))
const linked = (item) => !list.selecting.value && Boolean(item.product_name)

// Reads the selection's rows with their price fields, as the bulk writes take them.
function selectedRows() {
  const ids = new Set(list.selection.value)
  return list.rows.value.filter((row) => ids.has(row.name)).map((row) => ({ ...row, ...priceFields(row) }))
}

// Its own request so an inline edit's refusal shows in its popover, and a bulk run cannot abort it.
const priceAction = useAdminAction('catalog.set_variant_price', { quiet: true })
const bulkPriceAction = useAdminAction('catalog.set_variant_price', { quiet: true })
const { running: bulkRunning, run: runBulk } = useBulkAction()

function pricingError(fields) {
  if (!hasPrice(fields.discountedPrice)) return __('Enter a discounted price above zero.')
  return isPriceValid(fields) ? '' : __('Price must be higher than the discounted price.')
}

function repriceAll(label, selected, fieldsFor, sentences) {
  const view = list.listView.value
  const write = (row) => {
    const fields = fieldsFor(row)
    const error = pricingError(fields)
    if (error) return Promise.reject(new Error(error))
    return bulkPriceAction.submit({ style_attribute_variant: row.name, ...priceRates(fields) })
  }
  return runBulk(label, selected, write, {
    sentences,
    after: ({ failed }) => {
      if (view === list.listView.value) {
        list.selection.value = failed.map(({ item }) => item.name)
        if (!failed.length) list.endSelecting()
      }
      return list.reload()
    },
  })
}

// The variant-wide write the product page's matrix uses: one rate for every size under the variant.
async function savePrices(row, fields) {
  const error = pricingError(fields)
  if (error) return error
  try {
    await priceAction.submit({ style_attribute_variant: row.name, ...priceRates(fields) })
  } catch (refusal) {
    return errorMessage(refusal)
  }
  toast.success(
    row.size_count === 1
      ? __('Price updated for {0} (1 size)', [row.title])
      : __('Price updated for {0} ({1} sizes)', [row.title, row.size_count]),
  )
  list.reload()
  return ''
}

// A blank Price clears the crossed-out price, as 0 does.
function savePrice(row, rate) {
  return savePrices(row, { price: rate ?? 0, discountedPrice: priceFields(row).discountedPrice })
}

function saveDiscountedPrice(row, rate) {
  return savePrices(row, { price: priceFields(row).price, discountedPrice: rate })
}

const REPRICED = {
  all: (count) => (count === 1 ? __('1 item repriced') : __('{0} items repriced', [count])),
  some: (done, total, failed) => __('{0} of {1} items repriced. {2} failed', [done, total, failed]),
}

function raise(rate, pct) {
  return Math.round(rate * (1 + pct / 100) * 100) / 100
}

function bulkRaisePrice() {
  const selected = selectedRows()
  if (!selected.length) return

  dialog.prompt({
    title: selected.length === 1 ? __('Raise price on 1 item') : __('Raise price on {0} items', [selected.length]),
    message: __('Raises Price and Discounted price by this percentage, rounded to two decimal places.'),
    fields: [{ name: 'value', label: __('Raise by %'), type: 'number', required: true }],
    onConfirm: async ({ values }) => {
      const pct = Number(values.value) || 0
      const fieldsFor = (row) => ({
        price: row.price && raise(row.price, pct),
        discountedPrice: raise(row.discountedPrice, pct),
      })
      await repriceAll('Raise by %', selected, fieldsFor, REPRICED)
    },
  })
}

function bulkSetDiscountedPrice() {
  const selected = selectedRows()
  if (!selected.length) return

  dialog.prompt({
    title:
      selected.length === 1
        ? __('Set discounted price on 1 item')
        : __('Set discounted price on {0} items', [selected.length]),
    message: __('Shoppers pay this and see Price crossed out when it is higher.'),
    fields: [{ name: 'value', label: __('Discounted price'), type: 'number', required: true }],
    onConfirm: async ({ values }) => {
      const rate = Math.max(0, Number(values.value) || 0)
      const fieldsFor = (row) => ({ price: row.price, discountedPrice: rate })
      await repriceAll('Set discounted price', selected, fieldsFor, REPRICED)
    },
  })
}
</script>

<template>
  <AppPageHeader
    :title="__('Edit prices')"
    back-to="/products"
    :breadcrumbs="[{ label: __('Products'), route: '/products' }, { label: __('Edit prices') }]"
  />

  <PageBody>
    <ResourceList
      :list="list"
      :columns="columns"
      :row-route="(item) => (item.product_name ? productRoute(item.product_name) : null)"
      :row-height="{ desktop: Math.max(ia.density, 44) }"
      list-class="sm:min-w-[36rem] lg:min-w-[46rem]"
      :search-placeholder="__('Search products or SKU')"
      filter-doctype="Item"
      :sort-choices="SORT_CHOICES"
      selectable
      :bulk-selected-label="selectedLabel"
      :bulk-empty-label="__('Select items to act on them')"
      :bulk-busy="Boolean(bulkRunning)"
      :skeleton="{ thumb: 'size-7', lines: 2 }"
      empty-icon="lucide-tag"
      :empty-title="__('No sellable items yet')"
    >
      <template #bulk-actions>
        <Button :label="__('Raise by %')" :loading="bulkRunning === 'Raise by %'" @click="bulkRaisePrice" />
        <Button
          :label="__('Set discounted price')"
          :loading="bulkRunning === 'Set discounted price'"
          @click="bulkSetDiscountedPrice"
        />
      </template>

      <template #row="{ item, keyboardRow }">
        <!-- A row link can hold no control, so one stretched link sits under the z-10 price cells. -->
        <ListRow
          :value="item.name"
          :data-keyboard-row="keyboardRow"
          class="relative max-sm:py-2.5"
          :class="{
            'transition-colors duration-150 active:bg-surface-gray-2 sm:rounded-5 sm:hover:bg-surface-gray-1':
              linked(item),
          }"
        >
          <RouterLink
            v-if="linked(item)"
            :to="productRoute(item.product_name)"
            :aria-label="item.title"
            class="absolute inset-0 focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ink-gray-8 sm:rounded-5"
          />
          <ListCell>
            <div class="flex min-w-0 items-center gap-2.5">
              <Thumb :image="item.image" size="size-7" />
              <div class="min-w-0">
                <p class="truncate text-base-medium text-ink-gray-8" dir="auto" :title="item.title">
                  {{ item.title }}
                </p>
                <p class="truncate text-sm text-ink-gray-6">
                  <span dir="auto">{{ item.subtitle }}</span>
                  <span v-if="item.sku" class="lg:hidden"> · {{ item.sku }}</span>
                </p>
              </div>
            </div>
          </ListCell>
          <ListCell class="max-lg:hidden">
            <span class="truncate text-base text-ink-gray-7">{{ item.sku }}</span>
          </ListCell>
          <ListCell class="relative z-10 justify-end text-end">
            <EditableValue
              align="end"
              format="money"
              :model-value="priceFields(item).price ?? 0"
              :readonly="list.selecting.value"
              :label="__('Price')"
              :description="__('Enter 0 to remove the crossed-out price.')"
              :trigger-label="__('Edit price of {0}', [item.title])"
              empty-label="—"
              :submit="(rate) => savePrice(item, rate)"
            />
          </ListCell>
          <ListCell class="relative z-10 justify-end text-end">
            <EditableValue
              align="end"
              format="money"
              :model-value="priceFields(item).discountedPrice ?? 0"
              :readonly="list.selecting.value"
              :label="__('Discounted price')"
              :trigger-label="__('Edit discounted price of {0}', [item.title])"
              :submit="(rate) => saveDiscountedPrice(item, rate)"
            />
          </ListCell>
        </ListRow>
      </template>
    </ResourceList>
  </PageBody>
</template>
