<script setup>
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Alert, Button, Dropdown, ScrollArea, Skeleton, toast } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from 'frappe-ui/list'
import AppPageHeader from '../../components/AppPageHeader.vue'
import PageBody from '../../components/PageBody.vue'
import ListToolbar from '../../components/list/ListToolbar.vue'
import ListTabs from '../../components/ListTabs.vue'
import SearchInput from '../../components/SearchInput.vue'
import ListPagination from '../../components/ListPagination.vue'
import StatusBadge from '../../components/StatusBadge.vue'
import EmptyState from '../../components/EmptyState.vue'
import ResponsiveButton from '../../components/ResponsiveButton.vue'
import { labelTabs } from '../../components/order/orderView'
import { useAdminRead } from '../../data/api'
import {
  absoluteStorefrontUrl,
  defaultPageUrlPrefix,
  formatPageTimestamp,
  removePage,
  savePage,
  withPeriod,
} from '../../data/pages'
import { errorMessage } from '../../data/errors'
import { shortDate } from '../../data/format'
import { __ } from '../../data/translation'
import { ia } from '../../ia/store'
import { askConfirm } from '../../utils/confirmDialog'
import { useCreateQuery } from '../../utils/useCreateQuery'
import { useIsMobile } from '../../utils/useIsMobile'
import { useListQuery, useListScroll } from '../../utils/useListQuery'

const router = useRouter()
const isMobile = useIsMobile()

const TABS = [
  { label: __('All'), value: 'all', counted: true },
  { label: __('Published'), value: 'published', counted: true },
  { label: __('Not published'), value: 'unpublished', counted: true },
]

const SKELETON_ROWS = [
  { title: 'w-36', url: 'w-44', status: 'w-20', date: 'w-24' },
  { title: 'w-28', url: 'w-36', status: 'w-16', date: 'w-24' },
  { title: 'w-44', url: 'w-40', status: 'w-20', date: 'w-24' },
  { title: 'w-32', url: 'w-32', status: 'w-16', date: 'w-24' },
  { title: 'w-24', url: 'w-36', status: 'w-16', date: 'w-24' },
]

const { tab, search, page, pageSize } = useListQuery({
  tab: 'all',
  search: '',
  page: 1,
  pageSize: 20,
})

useCreateQuery(() => router.push('/storefront/pages/new'))

// Quiet read so initial load errors render in EmptyState without a duplicate toast;
// background refresh failures show the inline Alert banner with Try again.
const pagesRequest = useAdminRead('pages.get_pages', {
  params: () => ({
    tab: tab.value,
    search: search.value || undefined,
  }),
  refetch: true,
  quiet: true,
})

watch([tab, search], () => {
  page.value = 1
})

// Local mirror lets publish toggles update status in place without jumping the row away from the pointer.
const items = ref([])
const tabCounts = ref(null)

watch(
  () => pagesRequest.data,
  (data) => {
    if (!data) return
    items.value = (data.pages ?? []).map((row) => ({ ...row }))
    tabCounts.value = data.tab_counts ? { ...data.tab_counts } : null
  },
  { immediate: true },
)

const total = computed(() => items.value.length)
const urlPrefix = computed(() => pagesRequest.data?.url_prefix ?? defaultPageUrlPrefix())
const storefrontOrigin = computed(() => pagesRequest.data?.storefront_origin ?? '')

// Clamp page if deleting or filtering shrinks total pages, preventing a false empty state.
watch([total, pageSize], ([count, size]) => {
  const maxPage = Math.max(1, Math.ceil(count / Math.max(1, size)))
  if (page.value > maxPage) page.value = maxPage
  if (page.value < 1) page.value = 1
})

// get_pages answers with the matching list, so paging stays client-side.
const rows = computed(() =>
  items.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value),
)

useListScroll(rows)

const tabs = computed(() => labelTabs(TABS, tabCounts.value, Boolean(search.value)))
const isFiltered = computed(() => Boolean(search.value) || tab.value !== 'all')
const isStoreEmpty = computed(
  () => !pagesRequest.loading && !pagesRequest.error && !items.value.length && !isFiltered.value,
)
const isRefreshing = computed(() => pagesRequest.loading && items.value.length > 0)
const canRetry = computed(() => pagesRequest.error?.type !== 'PermissionError')

const loadErrorText = computed(() => {
  const detail = withPeriod(errorMessage(pagesRequest.error))
  return detail || __('Check your connection and try again.')
})

const isInitialLoading = computed(() => pagesRequest.loading && tabCounts.value === null && !items.value.length)
const filteredTitle = computed(() => {
  if (search.value) return __('No info pages match “{0}”', [search.value])
  if (tab.value === 'published') return __('No published info pages')
  return __('All info pages are published')
})

const filteredDescription = computed(() => {
  if (search.value) return __('Check the spelling or clear the search.')
  if (tab.value === 'published') return __('Publish a page to show it here.')
  return __('Pages you save as not published show up here.')
})

const showList = computed(() => (pagesRequest.loading && !pagesRequest.error) || rows.value.length > 0)

const retryAction = computed(() =>
  canRetry.value
    ? { label: __('Try again'), variant: 'subtle', theme: 'gray', onClick: () => pagesRequest.reload() }
    : undefined,
)

const pendingRows = ref(new Set())

function setRowPending(name, active) {
  const next = new Set(pendingRows.value)
  if (active) next.add(name)
  else next.delete(name)
  pendingRows.value = next
}

function detailRoute(name) {
  return `/storefront/pages/${encodeURIComponent(name)}`
}

function openRowFromCell(event, name) {
  const path = detailRoute(name)
  if (event.metaKey || event.ctrlKey) {
    window.open(router.resolve(path).href, '_blank', 'noopener')
    return
  }
  router.push(path)
}

function openStorefront(item) {
  if (!item.url) return
  window.open(item.url, '_blank', 'noopener')
}

async function copyLink(item) {
  const target = absoluteStorefrontUrl(item.url, storefrontOrigin.value)
  if (!target) return
  try {
    await navigator.clipboard.writeText(target)
    toast.success(__('Link copied'))
  } catch {
    toast.error(__('Could not copy link'))
  }
}

async function togglePublished(item) {
  if (pendingRows.value.has(item.name)) return
  const previous = item.published
  const next = previous ? 0 : 1
  setRowPending(item.name, true)
  item.published = next
  if (tabCounts.value) {
    tabCounts.value.published += next ? 1 : -1
    tabCounts.value.unpublished += next ? -1 : 1
  }
  try {
    const saved = await savePage({ name: item.name, published: next })
    if (!saved) {
      item.published = previous
      if (tabCounts.value) {
        tabCounts.value.published += previous ? 1 : -1
        tabCounts.value.unpublished += previous ? -1 : 1
      }
      return
    }
    item.published = saved.published ? 1 : 0
    item.modified = saved.modified ?? item.modified
    toast.success(saved.published ? __('Page published') : __('Page unpublished'))
    // If filtered to one status tab, remove the row cleanly once it no longer belongs here.
    if ((tab.value === 'published' && !item.published) || (tab.value === 'unpublished' && item.published)) {
      items.value = items.value.filter((row) => row.name !== item.name)
    }
  } finally {
    setRowPending(item.name, false)
  }
}

async function deleteItem(item) {
  if (pendingRows.value.has(item.name)) return
  const trigger = document.activeElement
  const confirmed = await askConfirm({
    title: __('Delete “{0}”?', [item.name]),
    message: __('Links to this page will stop working.'),
    confirmLabel: __('Delete page'),
    cancelLabel: __('Cancel'),
    returnFocus: () => trigger?.focus?.({ preventScroll: true }),
  })
  if (!confirmed) return
  setRowPending(item.name, true)
  try {
    if (!(await removePage(item.name))) return
    toast.success(__('Page deleted'))
    pagesRequest.reload()
  } finally {
    setRowPending(item.name, false)
  }
}

function rowActions(item) {
  const isBusy = pendingRows.value.has(item.name)
  return [
    {
      group: __('Page'),
      hideLabel: true,
      options: [
        {
          label: item.published ? __('View on store') : __('Preview on store'),
          icon: 'lucide-external-link',
          onClick: () => openStorefront(item),
        },
        {
          label: __('Copy link'),
          icon: 'lucide-link',
          onClick: () => copyLink(item),
        },
        {
          label: item.published ? __('Unpublish') : __('Publish'),
          icon: item.published ? 'lucide-eye-off' : 'lucide-eye',
          disabled: isBusy,
          onClick: () => togglePublished(item),
        },
      ],
    },
    {
      group: __('Danger'),
      hideLabel: true,
      options: [
        {
          label: __('Delete page'),
          icon: 'lucide-trash-2',
          theme: 'red',
          disabled: isBusy,
          onClick: () => deleteItem(item),
        },
      ],
    },
  ]
}

function clearSearch() {
  search.value = ''
}

function clearFilters() {
  search.value = ''
  tab.value = 'all'
}
</script>

<template>
  <AppPageHeader :title="__('Info Pages')">
    <template #actions>
      <ResponsiveButton
        :label="__('Create page')"
        icon="lucide-plus"
        variant="solid"
        theme="gray"
        route="/storefront/pages/new"
      />
    </template>
  </AppPageHeader>

  <PageBody>
    <!-- Render the first-load skeleton inside ListToolbar so it inherits the exact 28px height
         and responsive wrap rules at every breakpoint, and hide filters on an empty store. -->
    <ListToolbar v-if="isInitialLoading || (!isStoreEmpty && !(pagesRequest.error && !items.length))">
      <template #tabs>
        <Skeleton v-if="isInitialLoading" class="h-7 w-72 max-w-full rounded-4" aria-hidden="true" />
        <ListTabs v-else v-model="tab" :options="tabs" />
      </template>
      <template #search>
        <Skeleton v-if="isInitialLoading" class="h-7 w-full rounded-4" aria-hidden="true" />
        <SearchInput
          v-else
          v-model="search"
          class="w-full"
          :placeholder="__('Search pages')"
          :aria-label="__('Search info pages')"
        />
      </template>
    </ListToolbar>

    <!-- Keep previously loaded rows visible when a background refresh fails, instead of blanking the screen. -->
    <Alert
      v-if="pagesRequest.error && items.length"
      class="mt-3"
      theme="red"
      :title="__('Could not refresh info pages')"
      :description="loadErrorText"
      :primary-action="retryAction"
    />

    <EmptyState
      v-if="pagesRequest.error && !items.length"
      icon="lucide-triangle-alert"
      :title="__('Could not load info pages')"
      :description="loadErrorText"
    >
      <Button
        v-if="canRetry"
        variant="subtle"
        theme="gray"
        :label="__('Try again')"
        @click="pagesRequest.reload()"
      />
    </EmptyState>

    <template v-else>
      <ScrollArea
        v-if="showList"
        v-scroll-fade
        orientation="horizontal"
        class="mt-3"
        :aria-busy="pagesRequest.loading || undefined"
      >
        <div v-if="pagesRequest.loading && !items.length" role="status" class="sr-only">
          {{ __('Loading info pages…') }}
        </div>
        <!-- 44rem fits the five desktop tracks. On phones the header row hides, titles stay single-line
             for even row padding, and the status lane uses a fixed 6rem track for crisp vertical alignment. -->
        <List
          class="sm:min-w-[44rem]"
          :row-height="Math.max(ia.density, isMobile ? 60 : 44)"
          :columns="{
            base: ['minmax(0,1fr)', '6rem', '2.25rem'],
            sm: ['minmax(13rem,1.4fr)', 'minmax(11rem,1fr)', '8.5rem', '9.5rem', '2.5rem'],
          }"
        >
          <ListHeader class="text-ink-gray-6 max-sm:hidden">
            <ListHeaderCell>{{ __('Page') }}</ListHeaderCell>
            <ListHeaderCell>{{ __('Page URL') }}</ListHeaderCell>
            <ListHeaderCell>{{ __('Status') }}</ListHeaderCell>
            <ListHeaderCell class="justify-end">{{ __('Updated', null, 'Date last updated') }}</ListHeaderCell>
            <ListHeaderCell><span class="sr-only">{{ __('Actions') }}</span></ListHeaderCell>
          </ListHeader>

          <!-- Column-matched skeleton rows so Updated bars align right and the action column stays quiet. -->
          <template v-if="pagesRequest.loading && !items.length">
            <ListRow v-for="(row, index) in SKELETON_ROWS" :key="index" aria-hidden="true">
              <ListCell>
                <div class="min-w-0 flex-1 space-y-1.5">
                  <Skeleton class="h-3.5 max-w-full rounded-4" :class="row.title" />
                  <Skeleton class="h-3 w-28 max-w-full rounded-4 sm:hidden" />
                </div>
              </ListCell>
              <ListCell class="max-sm:hidden">
                <Skeleton class="h-3.5 max-w-full rounded-4" :class="row.url" />
              </ListCell>
              <ListCell class="max-sm:justify-end">
                <Skeleton class="h-5 rounded-full" :class="row.status" />
              </ListCell>
              <ListCell class="justify-end max-sm:hidden">
                <Skeleton class="h-3.5 rounded-4" :class="row.date" />
              </ListCell>
              <ListCell />
            </ListRow>
          </template>

          <div
            v-else
            class="transition-opacity duration-150 motion-reduce:transition-none"
            :class="{ 'opacity-60': isRefreshing }"
          >
            <ListRows :items="rows" row-key="name" v-slot="{ item }">
              <!-- Single stretched RouterLink per row (via after:inset-0 on the title link) keeps
                   exactly one row link in the accessibility tree, avoids nested interactive controls,
                   and lets non-link cells sit at z-10 so native hover tooltips remain reachable. -->
              <ListRow
                :value="item.name"
                class="relative cursor-pointer transition-colors duration-150 active:bg-surface-gray-2 sm:rounded-5 sm:hover:bg-surface-gray-1"
                :class="{ 'opacity-60': pendingRows.has(item.name) }"
              >
                <ListCell>
                  <!-- min-w-0 lets the title and mobile slug truncate inside the flex cell. -->
                  <div class="min-w-0">
                    <RouterLink
                      :to="detailRoute(item.name)"
                      class="block truncate text-start text-base-medium text-ink-gray-8 focus-visible:outline-none after:absolute after:inset-0 after:z-0 focus-visible:after:outline focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ink-gray-8 sm:after:rounded-5"
                      dir="auto"
                      :title="item.name"
                    >
                      {{ item.name }}
                    </RouterLink>
                    <p class="mt-0.5 flex items-center gap-1.5 text-sm text-ink-gray-6 sm:hidden">
                      <time
                        class="shrink-0 tabular-nums"
                        :datetime="item.modified"
                        :title="formatPageTimestamp(item.modified, { withYear: true })"
                      >
                        {{ shortDate(item.modified) }}
                      </time>
                      <span class="shrink-0" aria-hidden="true">·</span>
                      <span class="min-w-0 truncate" dir="ltr">{{ item.route }}</span>
                    </p>
                  </div>
                </ListCell>
                <ListCell class="max-sm:hidden">
                  <span
                    class="relative z-10 truncate text-sm"
                    dir="ltr"
                    :title="item.url"
                    @click="openRowFromCell($event, item.name)"
                  >
                    <span class="text-ink-gray-6">{{ urlPrefix }}</span>
                    <span class="text-ink-gray-8">{{ item.route }}</span>
                  </span>
                </ListCell>
                <ListCell class="max-sm:justify-end">
                  <StatusBadge
                    :status="item.published ? 'published' : 'unpublished'"
                    :label="item.published ? __('Published') : __('Not published')"
                  />
                </ListCell>
                <ListCell class="justify-end max-sm:hidden">
                  <time
                    class="relative z-10 text-sm tabular-nums text-ink-gray-6"
                    :datetime="item.modified"
                    :title="formatPageTimestamp(item.modified, { withYear: true })"
                    @click="openRowFromCell($event, item.name)"
                  >
                    {{ formatPageTimestamp(item.modified) }}
                  </time>
                </ListCell>
                <ListCell class="relative z-10 justify-end">
                  <Dropdown :options="rowActions(item)" align="end">
                    <Button
                      icon="lucide-ellipsis"
                      variant="ghost"
                      class="max-sm:-me-1 max-sm:size-10"
                      :aria-label="__('More actions for {0}', [item.name])"
                    />
                  </Dropdown>
                </ListCell>
              </ListRow>
            </ListRows>
          </div>
        </List>
      </ScrollArea>

      <ListPagination v-if="total" v-model:page="page" v-model:page-size="pageSize" :total="total" />

      <EmptyState
        v-if="!pagesRequest.loading && !rows.length"
        icon="lucide-file-text"
        :title="__('No info pages yet')"
        :description="__('Add pages like About us, Shipping, or Returns for your menus and footer.')"
        :filtered="isFiltered"
        filtered-icon="lucide-search-x"
        :filtered-title="filteredTitle"
        :filtered-description="filteredDescription"
      >
        <template v-if="isFiltered" #actions>
          <Button
            v-if="search"
            variant="subtle"
            theme="gray"
            :label="__('Clear search')"
            @click="clearSearch"
          />
          <Button
            v-if="tab !== 'all' || !search"
            :variant="search ? 'ghost' : 'subtle'"
            theme="gray"
            :label="__('Show all pages')"
            @click="clearFilters"
          />
        </template>
        <Button v-if="!isFiltered" variant="subtle" theme="gray" :label="__('Create page')" route="/storefront/pages/new" />
      </EmptyState>
    </template>
  </PageBody>
</template>
