<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Badge, Button, Checkbox, Dropdown, Skeleton, TextInput, toast } from 'frappe-ui'
import { DialogTitle } from 'reka-ui'
import EmptyState from './EmptyState.vue'
import FormDialog from './FormDialog.vue'
import SearchInput from './SearchInput.vue'
import Thumb from './Thumb.vue'
import { useAdminRead, useAdminAction, trySubmit } from '../data/api'
import { errorMessage } from '../data/errors'
import { __ } from '../data/translation'
import { askConfirm } from '../utils/confirmDialog'

const PAGE_LENGTH = 10
const BULK_PRODUCT_LIMIT = 100

const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({ collectionId: { type: String, required: true } })
const emit = defineEmits(['changed', 'deleted'])

const query = ref('')
const pages = ref(1)
watch(query, () => (pages.value = 1))

const collectionRequest = useAdminRead('catalog.get_collection_detail', {
  params: () => ({
    collection: props.collectionId,
    search: query.value || undefined,
    page_length: pages.value * PAGE_LENGTH,
  }),
  refetch: true,
})
const addAction = useAdminAction('catalog.add_products_to_collection')
const removeAction = useAdminAction('catalog.remove_products_from_collection')
const renameAction = useAdminAction('catalog.rename_collection')
const deleteAction = useAdminAction('catalog.delete_collection')

const collection = computed(() => collectionRequest.data)
const title = computed(() => collection.value?.title ?? __('Collection'))
const products = computed(() => collection.value?.products ?? [])
const productsLeft = computed(() => (collection.value?.total ?? 0) - products.value.length)

const changes = ref(new Map())

function isTicked(product) {
  return changes.value.get(product.name) ?? product.in_collection
}

function setTicked(product, ticked) {
  const next = new Map(changes.value)
  if (ticked === product.in_collection) next.delete(product.name)
  else next.set(product.name, ticked)
  changes.value = next
}

watch(products, (list) => {
  const next = new Map(changes.value)
  for (const product of list) {
    if (next.get(product.name) === product.in_collection) next.delete(product.name)
  }
  if (next.size !== changes.value.size) changes.value = next
})

const added = computed(() => [...changes.value].filter(([, ticked]) => ticked).map(([name]) => name))
const removed = computed(() => [...changes.value].filter(([, ticked]) => !ticked).map(([name]) => name))
const note = computed(() =>
  [
    added.value.length && __('{0} to add', [added.value.length]),
    removed.value.length && __('{0} to remove', [removed.value.length]),
  ]
    .filter(Boolean)
    .join(' · '),
)

async function submitInBatches(action, itemTemplates) {
  for (let index = 0; index < itemTemplates.length; index += BULK_PRODUCT_LIMIT) {
    const batch = itemTemplates.slice(index, index + BULK_PRODUCT_LIMIT)
    if (!(await trySubmit(action, { item_templates: batch, collection: props.collectionId }))) return false
  }
  return true
}

const saving = ref(false)

async function save() {
  saving.value = true
  try {
    const saved = (await submitInBatches(removeAction, removed.value)) && (await submitInBatches(addAction, added.value))
    if (!saved) {
      collectionRequest.reload()
      return
    }
  } finally {
    saving.value = false
  }
  changes.value = new Map()
  toast.success(__('Collection saved'))
  emit('changed')
  open.value = false
}

const editing = ref(false)
const draftTitle = ref('')
const titleRow = ref(null)

async function startRename() {
  draftTitle.value = title.value
  editing.value = true
  await nextTick()
  titleRow.value?.querySelector('input')?.select()
}

async function saveTitle() {
  const value = draftTitle.value.trim()
  if (!value || value === title.value) {
    editing.value = false
    return
  }
  if (!(await trySubmit(renameAction, { collection: props.collectionId, title: value }))) return
  editing.value = false
  toast.success(__('Renamed to "{0}"', [value]))
  collectionRequest.reload()
  emit('changed')
}

async function deleteCollection() {
  const count = collection.value?.count ?? 0
  const confirmed = await askConfirm({
    title: __('Delete "{0}"?', [title.value]),
    message: count
      ? __('Its {0} products stay in your store and keep their other collections.', [count])
      : __('Shoppers following a link to this collection will see no products.'),
    confirmLabel: __('Delete collection'),
    cancelLabel: __('Cancel'),
  })
  if (!confirmed || !(await trySubmit(deleteAction, { collection: props.collectionId }))) return
  toast.success(__('"{0}" deleted', [title.value]))
  changes.value = new Map()
  open.value = false
  emit('deleted')
}

const moreActions = computed(() => [
  { label: __('Delete'), icon: 'lucide-trash-2', theme: 'red', onClick: deleteCollection },
])
</script>

<template>
  <FormDialog
    v-model:open="open"
    size="2xl"
    :title="title"
    :primary-label="__('Save')"
    :primary-disabled="!changes.size"
    :loading="saving"
    :note="note"
    :dirty="changes.size > 0"
    @submit="save"
  >
    <template #title>
      <div ref="titleRow" class="flex min-w-0 flex-1 items-center gap-1">
        <template v-if="editing">
          <DialogTitle class="sr-only">{{ title }}</DialogTitle>
          <TextInput
            v-model="draftTitle"
            class="min-w-0 flex-1"
            :aria-label="__('Title')"
            @keydown.enter.prevent="saveTitle"
            @keydown.esc.stop.prevent="editing = false"
          />
          <Button :label="__('Cancel')" @click="editing = false" />
          <Button variant="solid" theme="gray" :label="__('Save')" :loading="renameAction.loading" @click="saveTitle" />
        </template>
        <template v-else>
          <DialogTitle class="min-w-0 truncate text-2xl-semibold text-ink-gray-8" dir="auto">{{ title }}</DialogTitle>
          <template v-if="collection">
            <Button variant="ghost" icon="lucide-pencil" :aria-label="__('Rename')" @click="startRename" />
            <span class="flex-1" />
            <Dropdown :options="moreActions">
              <Button variant="ghost" icon="lucide-ellipsis" :aria-label="__('More actions')" />
            </Dropdown>
          </template>
        </template>
      </div>
    </template>

    <SearchInput v-model="query" class="w-full" :placeholder="__('Search products')" />

    <div v-if="collectionRequest.loading && !collection" class="mt-3 space-y-2" aria-hidden="true">
      <div v-for="row in 5" :key="row" class="flex h-10 items-center gap-3">
        <Skeleton class="size-4 rounded-4" />
        <Skeleton class="size-8 rounded-4" />
        <Skeleton class="h-4 w-48 rounded-4" />
      </div>
    </div>

    <EmptyState
      v-else-if="collectionRequest.error"
      icon="lucide-triangle-alert"
      :title="__('Could not load this collection')"
      :description="errorMessage(collectionRequest.error)"
    />

    <template v-else>
      <ul class="mt-3 divide-y divide-outline-gray-1">
        <li v-for="product in products" :key="product.name">
          <label class="flex cursor-pointer items-center gap-3 py-2">
            <Checkbox :model-value="isTicked(product)" @update:model-value="(ticked) => setTicked(product, ticked)" />
            <Thumb :image="product.image" />
            <span class="min-w-0 flex-1 truncate text-base text-ink-gray-8" dir="auto">{{ product.title }}</span>
            <Badge v-if="product.disabled" variant="subtle" theme="gray" :label="__('Archived')" />
            <span class="shrink-0 text-sm text-ink-gray-5">{{ product.category }}</span>
          </label>
        </li>
      </ul>
      <p v-if="!products.length" class="py-6 text-center text-p-sm text-ink-gray-5">
        {{ query ? __('No products match “{0}”.', [query]) : __('No products yet.') }}
      </p>
      <Button
        v-if="productsLeft > 0"
        class="mt-1 w-full"
        variant="ghost"
        :label="__('Show more · {0} left', [productsLeft])"
        :loading="collectionRequest.loading"
        @click="pages++"
      />
    </template>
  </FormDialog>
</template>
