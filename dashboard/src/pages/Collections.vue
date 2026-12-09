<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Dropdown, Skeleton, Tree, dialog, toast } from 'frappe-ui'
import { useRouter } from 'vue-router'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import EmptyState from '../components/EmptyState.vue'
import { useAdminRead, useAdminAction, trySubmit } from '../data/api'
import { errorMessage } from '../data/errors'
import { __ } from '../data/translation'
import { askConfirm, askValue } from '../utils/confirmDialog'

const router = useRouter()

const treeRequest = useAdminRead('catalog.get_collection_nodes', { refetch: true })
const moveAction = useAdminAction('catalog.move_collection')
const createAction = useAdminAction('catalog.create_collection')
const renameAction = useAdminAction('catalog.rename_collection')
const deleteAction = useAdminAction('catalog.delete_collection')

// move_collection answers with the whole tree, so a drag shows its result without a second read.
const moved = ref(null)
const nodes = computed(() => moved.value ?? treeRequest.data ?? [])
watch(
  () => treeRequest.data,
  () => (moved.value = null),
)

function walk(list, visit, parent = '') {
  list.forEach((node, index) => {
    visit(node, { siblings: list, index, parent })
    walk(node.children, visit, node.name)
  })
}

const expandedKeys = ref([])
watch(
  nodes,
  (list) => {
    const keys = []
    walk(list, (node) => node.children.length && keys.push(node.name))
    expandedKeys.value = [...new Set([...expandedKeys.value, ...keys])]
  },
  { immediate: true },
)

function locate(name) {
  let found = null
  walk(nodes.value, (node, place) => {
    if (node.name === name) found = { node, ...place }
  })
  return found
}

async function move(name, parent, index) {
  if (!(await trySubmit(moveAction, { collection: name, parent, index }))) {
    treeRequest.reload()
    return
  }
  moved.value = moveAction.data
}

function onDragEnd(info) {
  if (!info) return
  move(String(info.node.name), info.to === null ? '' : String(info.to), info.newIndex)
}

// HTML5 drag never fires on a phone, so the row menu carries the same moves.
function shift(node, offset) {
  const place = locate(node.name)
  if (place) move(node.name, place.parent, place.index + offset)
}

function addCollection(parent = null) {
  dialog.prompt({
    title: parent ? __('New collection inside "{0}"', [parent.label]) : __('New collection'),
    message: __('A collection groups products the storefront can filter and browse by.'),
    fields: [{ name: 'title', label: __('Title'), required: true }],
    confirmLabel: __('Add collection'),
    onConfirm: async ({ values }) => {
      const created = await trySubmit(createAction, { title: values.title, parent: parent?.name ?? null })
      if (!created) return
      toast.success(__('"{0}" created', [values.title.trim()]))
      treeRequest.reload()
    },
  })
}

function renameCollection(node) {
  askValue({
    title: __('Rename collection'),
    label: __('Title'),
    value: node.label,
    confirmLabel: __('Rename'),
    submit: async (value) => {
      const title = value.trim()
      if (!(await trySubmit(renameAction, { collection: node.name, title }))) return false
      toast.success(__('Renamed to "{0}"', [title]))
      treeRequest.reload()
      return true
    },
  })
}

async function deleteCollection(node) {
  const confirmed = await askConfirm({
    title: __('Delete "{0}"?', [node.label]),
    message: node.count
      ? __('Its {0} products stay in your store and keep their other collections.', [node.count])
      : __('Shoppers following a link to this collection will see no products.'),
    confirmLabel: __('Delete collection'),
    cancelLabel: __('Cancel'),
  })
  if (!confirmed || !(await trySubmit(deleteAction, { collection: node.name }))) return
  toast.success(__('"{0}" deleted', [node.label]))
  treeRequest.reload()
}

function rowActions(node) {
  const place = locate(node.name)
  return [
    { label: __('Add collection inside'), icon: 'lucide-corner-down-right', onClick: () => addCollection(node) },
    { label: __('Rename'), icon: 'lucide-pencil', onClick: () => renameCollection(node) },
    { label: __('Move up'), icon: 'lucide-arrow-up', disabled: !place?.index, onClick: () => shift(node, -1) },
    {
      label: __('Move down'),
      icon: 'lucide-arrow-down',
      disabled: !place || place.index === place.siblings.length - 1,
      onClick: () => shift(node, 1),
    },
    {
      group: __('Danger'),
      options: [{ label: __('Delete'), icon: 'lucide-trash-2', theme: 'red', onClick: () => deleteCollection(node) }],
    },
  ]
}

function productCount(count) {
  return count === 1 ? __('1 product') : __('{0} products', [count])
}
</script>

<template>
  <AppPageHeader :title="__('Collections')">
    <template #actions>
      <Button :label="__('Create collection')" icon-left="lucide-plus" variant="solid" theme="gray" @click="addCollection()" />
    </template>
  </AppPageHeader>

  <PageBody width="wide">
    <div v-if="treeRequest.loading && !nodes.length" class="mt-3" aria-hidden="true">
      <div v-for="(width, index) in ['w-32', 'w-40', 'w-28', 'w-36']" :key="index" class="flex h-8 items-center gap-2">
        <Skeleton class="h-4 rounded-4" :class="width" />
        <Skeleton class="ms-auto h-3.5 w-16 shrink-0 rounded-4" />
      </div>
    </div>

    <EmptyState
      v-else-if="treeRequest.error"
      icon="lucide-triangle-alert"
      :title="__('Could not load your collections')"
      :description="errorMessage(treeRequest.error)"
    />

    <EmptyState
      v-else-if="!nodes.length"
      icon="lucide-layers"
      :title="__('No collections yet')"
      :description="__('Create one to group products the storefront can filter and browse by.')"
    >
      <Button variant="subtle" theme="gray" :label="__('Create collection')" @click="addCollection()" />
    </EmptyState>

    <template v-else>
      <p class="mt-3 text-p-sm text-ink-gray-5">
        {{ __('Drag a collection to reorder it or to nest it inside another.') }}
      </p>
      <Tree
        v-model:expanded="expandedKeys"
        class="mt-2"
        :nodes="nodes"
        node-key="name"
        draggable
        @drag-end="onDragEnd"
      >
        <template #item-label="{ node }">
          <button
            type="button"
            class="min-w-0 flex-1 truncate text-start text-base text-ink-gray-8 hover:underline"
            @click.stop="router.push({ name: 'CollectionDetail', params: { id: node.name } })"
          >
            {{ node.label }}
          </button>
        </template>
        <template #item-suffix="{ node }">
          <div class="flex items-center gap-2">
            <span class="shrink-0 text-end text-sm text-ink-gray-5 tabular-nums">{{ productCount(node.count) }}</span>
            <span @click.stop>
              <Dropdown :options="rowActions(node)">
                <Button variant="ghost" class="!size-5 shrink-0" :aria-label="__('Collection actions')">
                  <template #icon>
                    <span class="lucide-ellipsis size-4 text-ink-gray-5" aria-hidden="true" />
                  </template>
                </Button>
              </Dropdown>
            </span>
          </div>
        </template>
      </Tree>
    </template>
  </PageBody>
</template>
