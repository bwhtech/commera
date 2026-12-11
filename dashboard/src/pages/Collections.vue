<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Dropdown, ScrollArea, dialog, toast } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from 'frappe-ui/list'
import { useRoute, useRouter } from 'vue-router'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ListPagination from '../components/ListPagination.vue'
import ListSkeleton from '../components/ListSkeleton.vue'
import EmptyState from '../components/EmptyState.vue'
import SearchInput from '../components/SearchInput.vue'
import CollectionDialog from '../components/CollectionDialog.vue'
import { useAdminRead, useAdminAction, trySubmit } from '../data/api'
import { __ } from '../data/translation'
import { ia } from '../ia/store'
import { useIsMobile } from '../utils/useIsMobile'
import { useCreateQuery } from '../utils/useCreateQuery'
import { askConfirm } from '../utils/confirmDialog'

const route = useRoute()
const router = useRouter()

// The open collection lives in the URL, so a link to /collections/<id> lands on it.
const openCollection = computed(() => route.query.collection || '')
function showCollection(name) {
  router.push({ query: { ...route.query, collection: name } })
}
function closeCollection(isOpen) {
  if (isOpen) return
  const { collection, ...rest } = route.query
  router.replace({ query: rest })
}
const query = ref('')
const page = ref(1)
const pageSize = ref(20)

const collectionsRequest = useAdminRead('catalog.list_collections', {
  params: () => ({
    search: query.value || undefined,
    start: (page.value - 1) * pageSize.value,
    page_length: pageSize.value,
  }),
  refetch: true,
})
const createAction = useAdminAction('catalog.create_collection')
const deleteAction = useAdminAction('catalog.delete_collection')

watch(query, () => (page.value = 1))

const total = computed(() => collectionsRequest.data?.total ?? 0)
const rows = computed(() => collectionsRequest.data?.collections ?? [])
const isMobile = useIsMobile()

function addCollection() {
  dialog.prompt({
    title: __('New collection'),
    message: __('A collection groups products the storefront can filter and browse by.'),
    fields: [{ name: 'title', label: __('Title'), required: true }],
    confirmLabel: __('Add collection'),
    onConfirm: async ({ values }) => {
      if (!(await trySubmit(createAction, { title: values.title }))) return
      toast.success(__('"{0}" created', [values.title.trim()]))
      collectionsRequest.reload()
      showCollection(createAction.data.name)
    },
  })
}

useCreateQuery(addCollection)

async function deleteCollection(item) {
  const confirmed = await askConfirm({
    title: __('Delete "{0}"?', [item.title]),
    message: item.count
      ? __('Its {0} products stay in your store and keep their other collections.', [item.count])
      : __('Shoppers following a link to this collection will see no products.'),
    confirmLabel: __('Delete collection'),
    cancelLabel: __('Cancel'),
  })
  if (!confirmed || !(await trySubmit(deleteAction, { collection: item.name }))) return
  toast.success(__('"{0}" deleted', [item.title]))
  collectionsRequest.reload()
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
    <SearchInput v-model="query" class="w-full sm:w-56" :placeholder="__('Search collections')" />

    <ScrollArea orientation="horizontal" class="mt-3">
      <List :row-height="Math.max(ia.density, 44)" :columns="{ base: ['minmax(0,1fr)', 'auto', '2rem'], sm: ['1fr', '9rem', '2rem'] }">
        <ListHeader>
          <ListHeaderCell>{{ __('Collection') }}</ListHeaderCell>
          <ListHeaderCell>{{ __('Products') }}</ListHeaderCell>
          <ListHeaderCell />
        </ListHeader>
        <ListSkeleton v-if="collectionsRequest.loading && !rows.length" :columns="3" />
        <ListRows v-else :items="rows" row-key="name" v-slot="{ item }">
          <ListRow :route="{ query: { ...route.query, collection: item.name } }" :value="item.name">
            <ListCell>
              <p class="truncate text-base text-ink-gray-8 rtl:text-right" dir="auto" :title="item.title">{{ item.title }}</p>
            </ListCell>
            <ListCell>
              <span class="text-base text-ink-gray-7 tabular-nums">{{ isMobile ? item.count : productCount(item.count) }}</span>
            </ListCell>
            <ListCell class="justify-end">
              <span @click.stop.prevent>
                <Dropdown :options="rowActions(item)">
                  <Button icon="lucide-ellipsis" variant="ghost" :aria-label="__('More actions for {0}', [item.title])" />
                </Dropdown>
              </span>
            </ListCell>
          </ListRow>
        </ListRows>
      </List>
    </ScrollArea>

    <ListPagination v-if="total" v-model:page="page" v-model:page-size="pageSize" :total="total" />

    <EmptyState
      v-if="!collectionsRequest.loading && !rows.length"
      icon="lucide-layers"
      :title="__('No collections yet')"
      :description="__('Create one to group products the storefront can filter and browse by.')"
      :filtered="Boolean(query)"
      :filtered-title="__('No collections match that search')"
    >
      <Button v-if="!query" variant="subtle" theme="gray" :label="__('Create collection')" @click="addCollection" />
    </EmptyState>
  </PageBody>

  <CollectionDialog
    v-if="openCollection"
    :key="openCollection"
    :open="true"
    :collection-id="openCollection"
    @update:open="closeCollection"
    @changed="collectionsRequest.reload()"
  />
</template>
