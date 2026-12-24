<script setup>
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Button, Dropdown, toast } from 'frappe-ui'
import { ListCell, ListRow } from 'frappe-ui/list'
import AppPageHeader from '../../components/AppPageHeader.vue'
import PageBody from '../../components/PageBody.vue'
import ResourceList from '../../components/list/ResourceList.vue'
import StatusBadge from '../../components/StatusBadge.vue'
import ResponsiveButton from '../../components/ResponsiveButton.vue'
import { labelTabs } from '../../utils/listHelpers'
import { useResourceList } from '../../data/useResourceList'
import { absoluteStorefrontUrl, defaultPageUrlPrefix, formatPageTimestamp, removePage, savePage } from '../../data/pages'
import { shortDate } from '../../data/format'
import { __ } from '../../data/translation'
import { ia } from '../../ia/store'
import { askConfirm } from '../../utils/confirmDialog'
import { useCreateQuery } from '../../utils/useCreateQuery'
import { createWriteQueue } from '../../utils/sequence'

const router = useRouter()

const TABS = [
  { label: __('All'), value: 'all', counted: true },
  { label: __('Published'), value: 'published', counted: true },
  { label: __('Not published'), value: 'unpublished', counted: true },
]

const EMPTY_TABS = {
  published: { title: __('No published info pages'), description: __('Publish a page to show it here.') },
  unpublished: {
    title: __('All info pages are published'),
    description: __('Pages you save as not published show up here.'),
  },
}

// 44rem (list-class) fits the five desktop tracks; phones keep title, a fixed status lane, and actions.
const columns = [
  { key: 'title', label: __('Page'), width: { base: 'minmax(0,1fr)', sm: 'minmax(13rem,1.4fr)' } },
  { key: 'url', label: __('Page URL'), width: 'minmax(11rem,1fr)', hideBelow: 'sm' },
  { key: 'status', label: __('Status'), width: { base: '6rem', sm: '8.5rem' } },
  { key: 'modified', label: __('Updated', null, 'Date last updated'), width: '9.5rem', hideBelow: 'sm', align: 'end' },
  { key: 'actions', label: __('Actions'), width: { base: '2.25rem', sm: '2.5rem' } },
]

useCreateQuery(() => router.push('/storefront/pages/new'))

// get_pages answers with the whole matching set, so paging stays client-side.
const list = useResourceList({
  endpoint: 'pages.get_pages',
  rowsKey: 'pages',
  tabs: TABS,
  emptyTabs: EMPTY_TABS,
  emptyMessages: { searchAll: (q) => __('No info pages match “{0}”', [q]) },
  clientSidePaging: true,
  quiet: true,
  params: ({ tab, search }) => ({ tab, search: search || undefined }),
})

const { request, tab, page, pageSize } = list

// useCall keeps data in a shallow ref, so publish toggles edit this reactive copy in place.
const items = ref([])
const tabCounts = ref(null)

watch(
  () => request.data,
  (data) => {
    if (!data) return
    items.value = (data.pages ?? []).map((row) => ({ ...row }))
    tabCounts.value = data.tab_counts ? { ...data.tab_counts } : null
  },
  { immediate: true },
)

const total = computed(() => items.value.length)
const rows = computed(() => items.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
const view = {
  ...list,
  rows,
  total,
  tabs: computed(() => labelTabs(TABS, tabCounts.value, list.empty.value.isSearched)),
  isEmpty: computed(() => !request.loading && !request.error && !rows.value.length),
}

// A row leaving its status tab can empty the last page; step back to the one before.
watch([total, pageSize], ([count, size]) => {
  const maxPage = Math.max(1, Math.ceil(count / Math.max(1, size)))
  if (page.value > maxPage) page.value = maxPage
})

const urlPrefix = computed(() => request.data?.url_prefix ?? defaultPageUrlPrefix())
const storefrontOrigin = computed(() => request.data?.storefront_origin ?? '')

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

function shiftCounts(published) {
  if (!tabCounts.value) return
  tabCounts.value.published += published ? 1 : -1
  tabCounts.value.unpublished += published ? -1 : 1
}

// Switches on different rows share one request, so their writes wait their turn.
const queueWrite = createWriteQueue()

async function togglePublished(item) {
  if (pendingRows.value.has(item.name)) return
  const previous = item.published
  const next = previous ? 0 : 1
  setRowPending(item.name, true)
  item.published = next
  shiftCounts(next)
  try {
    const saved = await queueWrite(() => savePage({ name: item.name, published: next }))
    if (!saved) {
      item.published = previous
      shiftCounts(previous)
      return
    }
    item.published = saved.published ? 1 : 0
    item.modified = saved.modified ?? item.modified
    toast.success(saved.published ? __('Page published') : __('Page unpublished'))
    // A row that no longer belongs to the open status tab leaves it without a refetch.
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
    list.reload()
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
    <ResourceList
      :list="view"
      :columns="columns"
      :row-route="(item) => detailRoute(item.name)"
      :row-height="{ mobile: Math.max(ia.density, 60), desktop: Math.max(ia.density, 44) }"
      list-class="sm:min-w-[44rem]"
      :search-placeholder="__('Search pages')"
      empty-icon="lucide-file-text"
      :empty-title="__('No info pages yet')"
      :empty-description="__('Add pages like About us, Shipping, or Returns for your menus and footer.')"
      :search-all-label="__('Search all pages')"
      :error-title="__('Could not load info pages')"
      :refresh-error-title="__('Could not refresh info pages')"
      hide-header-on-mobile
      hide-toolbar-when-empty
    >
      <template #header-actions>
        <span class="sr-only">{{ __('Actions') }}</span>
      </template>

      <template #row="{ item, keyboardRow }">
        <!-- Single stretched RouterLink via after:inset-0 keeps one row link while z-10 cells keep hover tooltips. -->
        <ListRow
          :value="item.name"
          class="relative cursor-pointer transition-colors duration-150 active:bg-surface-gray-2 sm:rounded-5 sm:hover:bg-surface-gray-1"
          :class="{ 'opacity-60': pendingRows.has(item.name) }"
          :data-keyboard-row="keyboardRow"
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
      </template>

      <template #empty-actions>
        <Button variant="subtle" theme="gray" :label="__('Create page')" route="/storefront/pages/new" />
      </template>
    </ResourceList>
  </PageBody>
</template>
