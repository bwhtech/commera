<script setup>
import { computed, watch } from 'vue'
import { usePageQuery } from '../utils/pageWidth'
import { Badge, Button, ScrollArea } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListHeaderCellSort, ListRow, ListRows } from 'frappe-ui/list'
import { Filter } from '@framework/ui/Filter'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ListTabs from '../components/ListTabs.vue'
import ListToolbar from '../components/list/ListToolbar.vue'
import ListSortButton from '../components/list/ListSortButton.vue'
import FilterChips from '../components/list/FilterChips.vue'
import ListPagination from '../components/ListPagination.vue'
import ResponsiveButton from '../components/ResponsiveButton.vue'
import Thumb from '../components/Thumb.vue'
import EmptyState from '../components/EmptyState.vue'
import ListSkeleton from '../components/ListSkeleton.vue'
import BulkBar from '../components/BulkBar.vue'
import SearchInput from '../components/SearchInput.vue'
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

const {
  request: productsRequest,
  rows,
  total,
  tab,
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

watch(importsLanded, () => productsRequest.reload())

const sampleProductsRequest = useAdminRead('sample_products.get_sample_products')
const sampleCount = computed(() => sampleProductsRequest.data?.count ?? 0)

watch(sampleProductsChanged, () => {
  productsRequest.reload()
  sampleProductsRequest.reload()
})

const isEmpty = computed(() => !productsRequest.loading && !rows.value.length)

const archiveAction = useAdminAction('catalog.update_product', { quiet: true })
const { running: bulkRunning, run: runBulk } = useBulkAction()

async function archiveSelected() {
  const view = listView.value
  await runBulk('Archive', [...selection.value], (id) => archiveAction.submit({ item_template: id, disabled: 1 }), {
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

// Below `sm` the List drops to two tracks and below `lg` Collection hides, so the skeleton matches.
const skeletonColumns = computed(() => (isMobile.value ? 2 : isWide.value ? 4 : 3))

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
    <div v-if="!isStorefrontPublished && tab === 'published'" class="mb-3 flex items-center gap-2 text-p-sm text-ink-gray-6">
      <span class="lucide-lock size-3.5" aria-hidden="true" />
      {{ __('Your store is private. Preview your products before opening it to shoppers.') }}
    </div>
    <ListToolbar>
      <template #tabs><ListTabs v-model="tab" :options="tabs" /></template>
      <template #search><SearchInput v-model="query" class="w-full" :placeholder="__('Search products')" /></template>
      <div class="max-w-full">
        <Filter v-model="conditions" doctype="Item" :fields="fields" />
      </div>
      <!-- Last edited has no column, so the button names the order the list is in. -->
      <ListSortButton v-model="sort" :choices="SORT_CHOICES" />
      <ResponsiveButton
        :label="selecting ? __('Cancel selection') : __('Select')"
        icon="lucide-list-checks"
        :variant="selecting ? 'solid' : 'subtle'"
        theme="gray"
        @click="selecting ? endSelecting() : (selecting = true)"
      />
    </ListToolbar>
    <FilterChips v-model="conditions" :fields="fields" :clearable="rows.length > 0" />

    <BulkBar
      v-if="selecting"
      :count="selection.length"
      :selected-label="selection.length === 1 ? __('1 product selected') : __('{0} products selected', [selection.length])"
      :empty-label="__('Select products to act on them')"
      :busy="Boolean(bulkRunning) || changingCollections"
      @done="endSelecting"
    >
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
    </BulkBar>

    <div
      v-if="sampleCount"
      class="mt-3 flex flex-wrap items-center gap-3 rounded-5 border border-outline-gray-1 bg-surface-gray-1 px-3 py-2.5"
    >
      <span class="lucide-flask-conical size-4 shrink-0 text-ink-gray-6" aria-hidden="true" />
      <p class="min-w-0 flex-1 basis-64 text-base text-ink-gray-7">
        {{ __('Demo products are in your catalogue. Remove them when you add your own.') }}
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

    <ScrollArea v-if="!isEmpty" v-scroll-fade orientation="horizontal" class="mt-3">
      <!-- Min widths prevent 1fr track collapse on narrow panes; list-row-px-3 aligns headers with rows. -->
      <List
        v-model:selection="selection"
        class="list-row-px-3 sm:min-w-120 lg:min-w-160"
        :selectable="selecting"
        :row-height="isWide ? Math.max(ia.density, 44) : undefined"
        :columns="{
          base: ['minmax(0,1fr)', 'auto'],
          sm: ['minmax(0,1fr)', '8rem', '6rem'],
          lg: ['minmax(0,1fr)', '10rem', '9rem', '7rem'],
        }"
      >
        <!-- gray-6: frappe-ui's gray-5 header is 4.18:1, under AA for 13px text. style.css carries it to
             the sort buttons, which paint their own ink. -->
        <ListHeader class="text-ink-gray-6">
          <ListHeaderCellSort :direction="directionFor('title')" @click="toggleSort('title')">
            {{ __('Product') }}
          </ListHeaderCellSort>
          <ListHeaderCell class="max-lg:hidden">{{ __('Collection') }}</ListHeaderCell>
          <ListHeaderCellSort
            class="max-sm:hidden"
            align="end"
            :direction="directionFor('stock')"
            @click="toggleSort('stock')"
          >
            {{ __('Inventory') }}
          </ListHeaderCellSort>
          <ListHeaderCellSort align="end" :direction="directionFor('price')" @click="toggleSort('price')">
            {{ __('Price') }}
          </ListHeaderCellSort>
        </ListHeader>

        <!-- Skeleton on first load only so param refetches do not blank loaded rows. -->
        <ListSkeleton
          v-if="productsRequest.loading && !rows.length"
          :columns="skeletonColumns"
          :thumb="isMobile ? 'size-8' : ''"
          :lines="isMobile ? 3 : 1"
          row-class="max-sm:py-3 sm:max-lg:py-2.5"
        />

        <ListRows v-else :items="rows" row-key="name" v-slot="{ item }">
          <ListRow class="max-sm:py-3 sm:max-lg:py-2.5" :route="productRoute(item.name)" :value="item.name">
            <ListCell>
              <div class="flex min-w-0 items-center gap-2.5">
                <Thumb :image="item.image" />
                <div class="min-w-0">
                  <div class="flex min-w-0 items-center gap-2">
                    <p class="text-base text-ink-gray-8 max-lg:line-clamp-2 max-lg:break-words lg:truncate rtl:text-right" dir="auto" :title="item.title">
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
                    <span v-if="!item.published_count || item.stock_status !== 'out'" class="tabular-nums" :class="stockSummary(item).tone">{{ stockSummary(item).text }}</span>
                    <span v-if="stockSummary(item).note" class="tabular-nums" :class="stockSummary(item).noteTone">
                      {{ stockSummary(item).note }}
                    </span>
                  </p>
                </div>
              </div>
            </ListCell>
            <ListCell class="max-lg:hidden">
              <span class="truncate text-base text-ink-gray-7" :title="item.collections?.join(', ')">
                {{ collectionSummary(item) }}
              </span>
            </ListCell>
            <ListCell class="max-sm:hidden">
              <div class="flex w-full flex-col items-end tabular-nums">
                <span class="text-base" :class="stockSummary(item).tone">{{ stockSummary(item).text }}</span>
                <span v-if="stockSummary(item).note" class="text-sm" :class="stockSummary(item).noteTone">
                  {{ stockSummary(item).note }}
                </span>
              </div>
            </ListCell>
            <ListCell>
              <div class="flex w-full flex-col items-end tabular-nums">
                <span class="text-base text-ink-gray-8">{{ priceRange(item.price_from, item.price_to) }}</span>
                <span v-if="item.compare_at" class="text-sm text-ink-gray-6 line-through">
                  {{ money(item.compare_at) }}
                </span>
              </div>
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
      v-if="isEmpty"
      icon="lucide-package"
      :title="__('No products yet')"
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
        <Button :label="__('Search all products')" variant="subtle" theme="gray" @click="tab = 'all'" />
      </template>
      <div v-if="!empty.isFiltered" class="mt-2 flex flex-wrap justify-center gap-2">
        <Button :label="__('Import')" icon-left="lucide-upload" @click="openImport" />
        <Button
          :label="__('Generate demo products')"
          icon-left="lucide-package-plus"
          :loading="loadSampleProductsAction.loading"
          @click="loadSampleProducts"
        />
        <Button :label="__('Add product')" icon-left="lucide-plus" variant="solid" theme="gray" @click="openAddProduct" />
      </div>
    </EmptyState>
  </PageBody>
</template>

