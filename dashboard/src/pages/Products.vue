<script setup>
import { computed, watch } from 'vue'
import { usePageQuery } from '../utils/pageWidth'
import { Badge, Button } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import ResponsiveButton from '../components/ResponsiveButton.vue'
import Thumb from '../components/Thumb.vue'
import {
  DEFAULT_SORT,
  PRODUCT_TABS,
  filterFields,
  nextSort as productNextSort,
  productException,
  SORT_CHOICES,
  stockSummary,
  tabParams,
  toServerConditions,
} from '../components/product/productList'
import { useAdminRead, useAdminAction } from '../data/api'
import { useResourceList } from '../data/useResourceList'
import { pickCollectionFor, useCollections } from '../data/collections'
import { money, priceRange } from '../data/format'
import { listedVariantCount } from '../data/product'
import { useIsMobile } from '../utils/useIsMobile'
import { ia } from '../ia/store'
import { productRoute } from '../ia/routes'
import { importsLanded, openImport } from '../data/importFlow'
import { isStorefrontPublished } from '../data/storefront'
import { openAddProduct } from '../data/addProduct'
import {
  confirmRemoveSampleProducts,
  loadSampleProducts,
  loadSampleProductsAction,
  removeSampleProductsAction,
  sampleProductsChanged,
} from '../data/sampleProducts'
import { askConfirm } from '../utils/confirmDialog'
import { useBulkAction } from '../utils/useBulkAction'
import { __ } from '../data/translation'

const EMPTY_TABS = {
  published: { title: __('No products published yet'), description: __('Products you publish show up here.') },
  unpublished: { title: __('Every product is published'), description: __('Products not on your store yet show up here.') },
  archived: { title: __('No archived products'), description: __('Products you archive show up here.') },
}

const { collectionOptions, loading: changingCollections, load: loadCollections } = useCollections()
loadCollections()

const fields = computed(() => filterFields(collectionOptions.value.map((option) => option.label)))

const list = useResourceList({
  endpoint: 'catalog.get_products',
  rowsKey: 'products',
  tabs: PRODUCT_TABS,
  emptyTabs: EMPTY_TABS,
  emptyMessages: {
    searchAll: (q) => __('No products match "{0}"', [q]),
    searchInTab: (q, tabLabel) => __('No products match "{0}" in {1}', [q, tabLabel]),
    filters: __('No products match these filters'),
  },
  defaultSort: DEFAULT_SORT,
  nextSort: productNextSort,
  filterFields: fields,
  quiet: true,
  params: ({ tab, search, sort, page, pageSize, filters }) => ({
    ...tabParams(tab),
    search: search || undefined,
    sort_by: sort.key,
    sort_order: sort.direction,
    conditions: filters.length ? JSON.stringify(toServerConditions(filters, collectionOptions.value)) : undefined,
    start: (page - 1) * pageSize,
    page_length: pageSize,
  }),
})

const { request: productsRequest, tab, selection, listView, endSelecting } = list

watch(importsLanded, () => productsRequest.reload())

const sampleProductsRequest = useAdminRead('sample_products.get_sample_products')
const sampleCount = computed(() => sampleProductsRequest.data?.count ?? 0)

watch(sampleProductsChanged, () => {
  productsRequest.reload()
  sampleProductsRequest.reload()
})

const archiveAction = useAdminAction('catalog.update_product', { quiet: true })
const { running: bulkRunning, run: runBulk } = useBulkAction()

async function archiveSelected() {
  const ids = [...selection.value]
  if (!ids.length) return
  const confirmed = await askConfirm({
    title: ids.length === 1 ? __('Archive 1 product?') : __('Archive {0} products?', [ids.length]),
    message: __('Unpublishes selected products and hides them from your storefront. Past orders keep their line items.'),
    confirmLabel: ids.length === 1 ? __('Archive 1 product') : __('Archive {0} products', [ids.length]),
    cancelLabel: __('Cancel'),
  })
  if (!confirmed) return
  const view = listView.value
  await runBulk('Archive', ids, (id) => archiveAction.submit({ item_template: id, disabled: 1 }), {
    sentences: {
      all: (count) => (count === 1 ? __('1 product archived') : __('{0} products archived', [count])),
      some: (done, total, failed) => __('{0} of {1} products archived. {2} failed', [done, total, failed]),
    },
    after: ({ failed }) => {
      if (view === listView.value) {
        selection.value = failed.map(({ item }) => item)
        if (!failed.length) endSelecting()
      }
      return productsRequest.reload()
    },
  })
}

function changeCollection(mode) {
  const itemTemplates = [...selection.value]
  pickCollectionFor(itemTemplates, {
    label: itemTemplates.length === 1 ? __('1 product') : __('{0} products', [itemTemplates.length]),
    mode,
    onDone: () => {
      endSelecting()
      productsRequest.reload()
    },
  })
}

const isMobile = useIsMobile()
const isWide = usePageQuery('(min-width: 1024px)')

const columns = [
  { key: 'product', label: __('Product'), sortKey: 'title' },
  { key: 'collection', label: __('Collection'), width: '10rem', hideBelow: 'lg' },
  { key: 'inventory', label: __('Inventory'), width: { sm: '8rem', lg: '9rem' }, hideBelow: 'sm', align: 'end', sortKey: 'stock' },
  { key: 'price', label: __('Price'), width: { base: 'auto', sm: '6rem', lg: '7rem' }, align: 'end', sortKey: 'price' },
]

const selectedLabel = (count) => (count === 1 ? __('1 product selected') : __('{0} products selected', [count]))

// Show item code only when its letters/digits differ from the title (ignores hyphenated duplicates).
const codeKey = (text) => (text ?? '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '')

// The variant count leads: a phone cuts the line short, and the count is what a seller reads.
function productSubtitle(product) {
  const variants = listedVariantCount(product)
  return [
    variants ? (variants === 1 ? __('1 variant') : __('{0} variants', [variants])) : '',
    codeKey(product.name) !== codeKey(product.title) ? product.name : '',
  ].filter(Boolean).join(' · ')
}

function collectionSummary(product) {
  const [first, ...others] = product.collections ?? []
  if (!first) return '—'
  return others.length ? `${first} +${others.length}` : first
}
</script>

<template>
  <AppPageHeader :title="__('Products')">
    <template #actions>
      <ResponsiveButton :label="__('Import')" icon="lucide-upload" @click="openImport" />
      <Button :label="__('Add product')" icon-left="lucide-plus" variant="solid" theme="gray" @click="openAddProduct" />
    </template>
  </AppPageHeader>

  <PageBody>
    <!-- Min widths keep the 1fr product track from collapsing on narrow panes. -->
    <ResourceList
      :list="list"
      :columns="columns"
      :row-route="(item) => productRoute(item.name)"
      :row-height="isWide ? Math.max(ia.density, 44) : null"
      row-class="max-sm:py-3 sm:max-lg:py-2.5"
      list-class="sm:min-w-120 lg:min-w-160"
      :search-placeholder="__('Search products')"
      filter-doctype="Item"
      :sort-choices="SORT_CHOICES"
      selectable
      :bulk-selected-label="selectedLabel"
      :bulk-empty-label="__('Select products to act on them')"
      :bulk-busy="Boolean(bulkRunning) || changingCollections"
      :skeleton="{ thumb: isMobile ? 'size-8' : '', lines: isMobile ? 3 : 1, rowClass: 'max-sm:py-3 sm:max-lg:py-2.5' }"
      empty-icon="lucide-package"
      :empty-title="__('No products yet')"
      :empty-filtered-icon="list.empty.value.isSearched ? 'lucide-search-x' : 'lucide-inbox'"
      :search-all-label="__('Search all products')"
    >
      <template #banner>
        <div v-if="!isStorefrontPublished && tab === 'published'" class="mb-3 flex items-center gap-2 text-p-sm text-ink-gray-6">
          <span class="lucide-lock size-3.5" aria-hidden="true" />
          {{ __('Your store is private. Preview your products before opening it to shoppers.') }}
        </div>
      </template>

      <template #bulk-actions>
        <Button :label="__('Add to collection')" :loading="changingCollections" @click="changeCollection('add')" />
        <Button
          :label="__('Remove from collection')"
          :loading="changingCollections"
          @click="changeCollection('remove')"
        />
        <Button
          :label="__('Archive')"
          theme="red"
          variant="subtle"
          :loading="bulkRunning === 'Archive'"
          @click="archiveSelected"
        />
      </template>

      <template #before-list>
        <div
          v-if="sampleCount"
          class="mt-3 flex flex-wrap items-center gap-3 rounded-5 border border-outline-gray-1 bg-surface-gray-1 px-3 py-2.5"
        >
          <span class="lucide-flask-conical size-4 shrink-0 text-ink-gray-6" aria-hidden="true" />
          <p class="min-w-0 flex-1 basis-64 text-base text-ink-gray-7">
            {{ __('Demo products are in your catalog. Remove them when you add your own.') }}
          </p>
          <Button
            variant="outline"
            theme="gray"
            size="md"
            class="shadow-sm !border-transparent"
            :label="__('Remove demo products')"
            :loading="removeSampleProductsAction.loading"
            @click="confirmRemoveSampleProducts"
          />
        </div>
      </template>

      <template #cell-product="{ item }">
        <div class="flex min-w-0 items-center gap-2.5">
          <Thumb :image="item.image" />
          <div class="min-w-0">
            <div class="flex min-w-0 items-center gap-2">
              <p
                class="text-base-medium text-ink-gray-8 max-lg:line-clamp-2 max-lg:break-words lg:truncate rtl:text-right"
                dir="auto"
                :title="item.title"
              >
                {{ item.title }}
              </p>
              <Badge
                v-if="productException(item, tab)"
                class="shrink-0 max-sm:hidden"
                variant="subtle"
                v-bind="productException(item, tab)"
              />
            </div>
            <p v-if="productSubtitle(item)" class="truncate text-sm text-ink-gray-6 tabular-nums">
              {{ productSubtitle(item) }}
            </p>
            <p class="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm sm:hidden">
              <Badge v-if="productException(item, tab)" variant="subtle" v-bind="productException(item, tab)" />
              <span
                v-if="!item.published_count || item.stock_status !== 'out'"
                class="tabular-nums"
                :class="stockSummary(item).tone"
              >
                {{ stockSummary(item).text }}
              </span>
              <span v-if="stockSummary(item).note" class="tabular-nums" :class="stockSummary(item).noteTone">
                {{ stockSummary(item).note }}
              </span>
            </p>
          </div>
        </div>
      </template>

      <template #cell-collection="{ item }">
        <span class="truncate text-base text-ink-gray-7" :title="item.collections?.join(', ')">
          {{ collectionSummary(item) }}
        </span>
      </template>

      <template #cell-inventory="{ item }">
        <div class="flex w-full flex-col items-end tabular-nums">
          <span class="text-base" :class="stockSummary(item).tone">{{ stockSummary(item).text }}</span>
          <span v-if="stockSummary(item).note" class="text-sm" :class="stockSummary(item).noteTone">
            {{ stockSummary(item).note }}
          </span>
        </div>
      </template>

      <template #cell-price="{ item }">
        <div class="flex w-full flex-col items-end tabular-nums">
          <span class="text-base text-ink-gray-8">{{ priceRange(item.price_from, item.price_to) }}</span>
          <span v-if="item.compare_at" class="text-sm text-ink-gray-6 line-through">
            {{ money(item.compare_at) }}
          </span>
        </div>
      </template>

      <template #empty-actions>
        <Button :label="__('Import')" icon-left="lucide-upload" @click="openImport" />
        <Button
          :label="__('Generate demo products')"
          icon-left="lucide-package-plus"
          :loading="loadSampleProductsAction.loading"
          @click="loadSampleProducts"
        />
        <Button :label="__('Add product')" icon-left="lucide-plus" variant="solid" theme="gray" @click="openAddProduct" />
      </template>
    </ResourceList>
  </PageBody>
</template>
