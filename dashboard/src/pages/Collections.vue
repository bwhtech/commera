<script setup>
import { computed } from 'vue'
import { Button, Dropdown, dialog, toast } from 'frappe-ui'
import { ListCell, ListRow } from 'frappe-ui/list'
import { useRoute, useRouter } from 'vue-router'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import CollectionDialog from '../components/CollectionDialog.vue'
import { useAdminAction, trySubmit } from '../data/api'
import { useResourceList } from '../data/useResourceList'
import { __ } from '../data/translation'
import { ia } from '../ia/store'
import { useIsMobile } from '../utils/useIsMobile'
import { useCreateQuery } from '../utils/useCreateQuery'
import { askConfirm } from '../utils/confirmDialog'

const route = useRoute()
const router = useRouter()

const SORT_CHOICES = [
  { key: 'title', direction: 'asc', label: __('Title, A to Z') },
  { key: 'count', direction: 'desc', label: __('Most products') },
  { key: 'count', direction: 'asc', label: __('Fewest products') },
]

const columns = [
  {
    key: 'title',
    label: __('Collection'),
    width: { base: 'minmax(0,1fr)', sm: 'minmax(12rem,1fr)' },
    sortKey: 'title',
  },
  { key: 'count', label: __('Products'), width: { base: 'auto', sm: '9rem' }, align: 'end', sortKey: 'count' },
  { key: 'actions', label: '', width: '2.5rem', align: 'end' },
]

const list = useResourceList({
  endpoint: 'catalog.list_collections',
  rowsKey: 'collections',
  rowKey: 'name',
  tabs: [],
  emptyMessages: { searchAll: () => __('No collections match that search') },
  defaultSort: { key: 'title', direction: 'asc' },
  ascSortKeys: ['title'],
  quiet: true,
  params: ({ search, sort, page, pageSize }) => ({
    search: search || undefined,
    sort_by: sort.key,
    sort_order: sort.direction,
    start: (page - 1) * pageSize,
    page_length: pageSize,
  }),
})

const createAction = useAdminAction('catalog.create_collection')
const deleteAction = useAdminAction('catalog.delete_collection')
const isMobile = useIsMobile()

// The dialog lives in the query, so a row opens it without leaving the list or its page.
const openCollection = computed(() => route.query.collection || '')
const collectionRoute = (item) => ({ query: { ...route.query, collection: item.name } })

function showCollection(name) {
  router.push({ query: { ...route.query, collection: name } })
}

function closeCollection(isOpen) {
  if (isOpen) return
  const { collection, ...rest } = route.query
  router.replace({ query: rest })
}

function addCollection() {
  dialog.prompt({
    title: __('New collection'),
    message: __('A collection groups products the storefront can filter and browse by.'),
    fields: [{ name: 'title', label: __('Title'), required: true }],
    confirmLabel: __('Add collection'),
    cancelLabel: __('Cancel'),
    onConfirm: async ({ values }) => {
      if (!(await trySubmit(createAction, { title: values.title }))) return
      toast.success(__('"{0}" created', [values.title.trim()]))
      list.reload()
      showCollection(createAction.data.name)
    },
  })
}

useCreateQuery(addCollection)

async function deleteCollection(item) {
  const confirmed = await askConfirm({
    title: __('Delete "{0}"?', [item.title]),
    message: item.count === 1
      ? __(
          'Its 1 product stays in your store and keeps its other collections. Links to this collection will show all products instead.',
        )
      : item.count > 1
        ? __(
            'Its {0} products stay in your store and keep their other collections. Links to this collection will show all products instead.',
            [item.count],
          )
        : __('Links to this collection will show all products instead.'),
    confirmLabel: __('Delete collection'),
    cancelLabel: __('Cancel'),
  })
  if (!confirmed || !(await trySubmit(deleteAction, { collection: item.name }))) return
  toast.success(__('"{0}" deleted', [item.title]))
  list.reload()
}

function rowActions(item) {
  return [{ label: __('Delete'), icon: 'lucide-trash-2', theme: 'red', onClick: () => deleteCollection(item) }]
}

function productCount(count) {
  return count === 1 ? __('1 product') : __('{0} products', [count])
}
</script>

<template>
  <AppPageHeader :title="__('Collections')">
    <template #actions>
      <Button :label="__('Create collection')" icon-left="lucide-plus" variant="solid" theme="gray" @click="addCollection" />
    </template>
  </AppPageHeader>

  <PageBody>
    <ResourceList
      :list="list"
      :columns="columns"
      :row-route="collectionRoute"
      :row-height="Math.max(ia.density, 44)"
      :search-placeholder="__('Search collections')"
      :sort-choices="SORT_CHOICES"
      empty-icon="lucide-layers"
      :empty-title="__('No collections yet')"
      :empty-description="__('Create one to group products the storefront can filter and browse by.')"
    >
      <template #header-actions>
        <span class="sr-only">{{ __('Actions') }}</span>
      </template>

      <template #row="{ item, keyboardRow }">
        <!-- One stretched RouterLink opens the collection; the z-10 menu cell keeps its button out of the link. -->
        <ListRow
          :value="item.name"
          class="relative cursor-pointer transition-colors duration-150 active:bg-surface-gray-2 sm:rounded-5 sm:hover:bg-surface-gray-1"
          :data-keyboard-row="keyboardRow"
        >
          <ListCell>
            <RouterLink
              :to="collectionRoute(item)"
              class="block min-w-0 truncate text-start text-base-medium text-ink-gray-8 focus-visible:outline-none after:absolute after:inset-0 after:z-0 focus-visible:after:outline focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ink-gray-8 sm:after:rounded-5"
              dir="auto"
              :title="item.title"
            >
              {{ item.title }}
            </RouterLink>
          </ListCell>
          <ListCell class="justify-end text-end">
            <span class="text-base tabular-nums text-ink-gray-7">
              {{ isMobile ? item.count : productCount(item.count) }}
            </span>
          </ListCell>
          <ListCell class="relative z-10 justify-end">
            <Dropdown :options="rowActions(item)" align="end">
              <Button
                icon="lucide-ellipsis"
                variant="ghost"
                :aria-label="__('More actions for {0}', [item.title])"
              />
            </Dropdown>
          </ListCell>
        </ListRow>
      </template>

      <template #empty-actions>
        <Button variant="subtle" theme="gray" :label="__('Create collection')" @click="addCollection" />
      </template>
    </ResourceList>
  </PageBody>

  <CollectionDialog
    v-if="openCollection"
    :key="openCollection"
    :open="true"
    :collection-id="openCollection"
    @update:open="closeCollection"
    @changed="list.reload()"
  />
</template>
