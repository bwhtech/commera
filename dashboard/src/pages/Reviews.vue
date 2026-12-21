<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { Avatar, Rating, Switch, toast } from 'frappe-ui'
import { ListCell, ListRow } from 'frappe-ui/list'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import { useAdminAction } from '../data/api'
import { useResourceList } from '../data/useResourceList'
import { errorMessage } from '../data/errors'
import { initialOf, shortDate } from '../data/format'
import { __ } from '../data/translation'
import { labelTabs } from '../utils/listHelpers'
import { ia } from '../ia/store'

const TABS = [
  { label: __('Unpublished'), value: 'unpublished', counted: true },
  { label: __('Published'), value: 'published', counted: true },
]

// Only Published needs its own empty copy: Unpublished is the default tab and uses the list's own.
const EMPTY_TABS = {
  published: {
    title: __('No published reviews yet'),
    description: __('Publish a review from the Unpublished tab to see it here.'),
  },
}

const SORT_CHOICES = [
  { key: 'date', direction: 'desc', label: __('Newest') },
  { key: 'date', direction: 'asc', label: __('Oldest') },
  { key: 'rating', direction: 'desc', label: __('Highest rated') },
  { key: 'rating', direction: 'asc', label: __('Lowest rated') },
]

const FILTER_FIELDS = [
  { fieldname: 'rating', label: __('Rating'), fieldtype: 'Int' },
  { fieldname: 'verified_purchase', label: __('Verified purchase'), fieldtype: 'Check' },
  { fieldname: 'creation', label: __('Submitted', null, 'Date a review was submitted'), fieldtype: 'Date' },
]

// Phones keep the review and its switch; a scroll they cannot see reads as a fault, not more table.
const columns = [
  {
    key: 'review',
    label: __('Review', null, 'Product review'),
    width: { base: 'minmax(0,1fr)', sm: 'minmax(14rem,1fr)' },
    sortKey: 'rating',
  },
  { key: 'product', label: __('Product'), width: '9rem', hideBelow: 'sm' },
  { key: 'shopper', label: __('Shopper'), width: '9rem', hideBelow: 'lg' },
  {
    key: 'submitted',
    label: __('Submitted', null, 'Date a review was submitted'),
    width: '7rem',
    hideBelow: 'sm',
    sortKey: 'date',
  },
  { key: 'published', label: __('Published'), width: { base: 'auto', sm: '5.5rem' }, align: 'end' },
]

// Approve-first: a new review lands unpublished, so that tab is the merchant's normal queue.
const list = useResourceList({
  endpoint: 'reviews.get_reviews',
  rowsKey: 'reviews',
  rowKey: 'name',
  tabs: TABS,
  defaultTab: 'unpublished',
  emptyTabs: EMPTY_TABS,
  emptyMessages: { searchAll: () => __('No reviews match that search') },
  defaultSort: { key: 'date', direction: 'desc' },
  filterFields: FILTER_FIELDS,
  quiet: true,
  params: ({ tab, search, sort, page, pageSize, filters }) => ({
    tab,
    search: search || undefined,
    sort_by: sort.key,
    sort_order: sort.direction,
    conditions: filters.length ? JSON.stringify(filters) : undefined,
    start: (page - 1) * pageSize,
    page_length: pageSize,
  }),
})

const reviewRoute = (item) => `/reviews/${item.name}`

const publishAction = useAdminAction('reviews.set_published', { quiet: true })

// useCall keeps data in a shallow ref, so switch flips and tab counts live here until the next load.
const localPublished = reactive({})
const tabCounts = ref(null)
watch(
  () => list.request.data,
  (data) => {
    Object.keys(localPublished).forEach((name) => delete localPublished[name])
    tabCounts.value = data?.tab_counts ? { ...data.tab_counts } : null
  },
  { immediate: true },
)
const isPublished = (item) => Boolean(localPublished[item.name] ?? item.is_published)
const tabs = computed(() => labelTabs(TABS, tabCounts.value, list.empty.value.isSearched))
const viewList = { ...list, tabs }

function shiftCounts(published) {
  if (!tabCounts.value) return
  tabCounts.value.published += published ? 1 : -1
  tabCounts.value.unpublished += published ? -1 : 1
}

// Writes are chained: a second submit would abort the first, which the server may still apply.
// A row's own switch waits while its write is pending; a refusal restores it and says why.
const pending = reactive(new Set())
let queue = Promise.resolve()

async function togglePublished(item) {
  if (pending.has(item.name)) return
  const nextValue = !isPublished(item)
  localPublished[item.name] = nextValue
  shiftCounts(nextValue)
  pending.add(item.name)
  const write = queue.then(() => publishAction.submit({ name: item.name, published: nextValue }))
  queue = write.catch(() => {})
  try {
    await write
  } catch (error) {
    localPublished[item.name] = !nextValue
    shiftCounts(!nextValue)
    toast.error(errorMessage(error))
  } finally {
    pending.delete(item.name)
  }
}
</script>

<template>
  <AppPageHeader :title="__('Reviews')" />

  <PageBody>
    <!-- Min widths keep the 1fr review track from collapsing under the fixed columns. -->
    <ResourceList
      :list="viewList"
      :columns="columns"
      :row-route="reviewRoute"
      :row-height="Math.max(ia.density, 48)"
      list-class="sm:min-w-[40rem] lg:min-w-[50rem]"
      :search-placeholder="__('Search reviews')"
      filter-doctype="Product Review"
      :sort-choices="SORT_CHOICES"
      empty-icon="lucide-star"
      :empty-title="__('No reviews waiting on you')"
      :empty-description="__('New reviews land here for you to approve before they reach the storefront.')"
    >
      <template #row="{ item, keyboardRow }">
        <!-- One stretched RouterLink opens the review; the z-10 switch cell sits above it. -->
        <ListRow
          :value="item.name"
          class="relative cursor-pointer transition-colors duration-150 active:bg-surface-gray-2 sm:rounded-5 sm:hover:bg-surface-gray-1"
          :data-keyboard-row="keyboardRow"
        >
          <ListCell>
            <div class="flex min-w-0 items-center gap-2.5">
              <Rating :model-value="item.rating" disabled size="sm" />
              <div class="min-w-0">
                <RouterLink
                  :to="reviewRoute(item)"
                  class="block truncate text-start text-base-medium text-ink-gray-8 focus-visible:outline-none after:absolute after:inset-0 after:z-0 focus-visible:after:outline focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ink-gray-8 sm:after:rounded-5"
                  dir="auto"
                  :title="item.review_title || __('Untitled review')"
                >
                  {{ item.review_title || __('Untitled review') }}
                </RouterLink>
                <p class="truncate text-sm text-ink-gray-6" dir="auto">{{ item.comment }}</p>
              </div>
            </div>
          </ListCell>
          <ListCell class="max-sm:hidden">
            <span class="truncate text-base text-ink-gray-7" dir="auto" :title="item.product?.name">
              {{ item.product?.name ?? '—' }}
            </span>
          </ListCell>
          <ListCell class="max-lg:hidden">
            <div class="flex min-w-0 items-center gap-2">
              <Avatar :label="item.shopper" size="sm">
                <span class="flex size-full items-center justify-center">{{ initialOf(item.shopper) }}</span>
              </Avatar>
              <span class="truncate text-base text-ink-gray-7" dir="auto">{{ item.shopper }}</span>
            </div>
          </ListCell>
          <ListCell class="max-sm:hidden">
            <time class="text-sm tabular-nums text-ink-gray-6" :datetime="item.creation">
              {{ shortDate(item.creation) }}
            </time>
          </ListCell>
          <ListCell class="relative z-10 justify-end">
            <Switch
              :model-value="isPublished(item)"
              :disabled="pending.has(item.name)"
              :aria-label="__('Published')"
              @update:model-value="togglePublished(item)"
            />
          </ListCell>
        </ListRow>
      </template>
    </ResourceList>
  </PageBody>
</template>
