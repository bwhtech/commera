<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useDebounceFn, useElementVisibility } from '@vueuse/core'
import { Badge, Button, Checkbox, Skeleton, Spinner, toast } from 'frappe-ui'
import { DialogTitle } from 'reka-ui'
import DialogShell from './DialogShell.vue'
import EmptyState from './EmptyState.vue'
import SearchInput from './SearchInput.vue'
import Thumb from './Thumb.vue'
import { useAdminRead, useAdminAction, trySubmit } from '../data/api'
import { errorMessage } from '../data/errors'
import { __ } from '../data/translation'

const PAGE_LENGTH = 10
const BULK_PRODUCT_LIMIT = 100
const SAVE_DELAY = 800

const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({ collectionId: { type: String, required: true } })
const emit = defineEmits(['changed'])

const query = ref('')
const offset = ref(0)
watch(query, () => (offset.value = 0))

const collectionRequest = useAdminRead('catalog.get_collection_detail', {
  params: () => ({
    collection: props.collectionId,
    search: query.value || undefined,
    start: offset.value,
    page_length: PAGE_LENGTH,
  }),
  refetch: true,
})
const addAction = useAdminAction('catalog.add_products_to_collection')
const removeAction = useAdminAction('catalog.remove_products_from_collection')
const renameAction = useAdminAction('catalog.rename_collection')

const collection = computed(() => collectionRequest.data)
const renamedTitle = ref('')
const title = computed(() => renamedTitle.value || collection.value?.title || __('Collection'))

const products = ref([])
watch(
  () => collectionRequest.data,
  (data) => {
    if (!data) return
    if (!offset.value) {
      products.value = data.products
      return
    }
    const loaded = new Set(products.value.map((product) => product.name))
    products.value = [...products.value, ...data.products.filter((product) => !loaded.has(product.name))]
  },
)
const hasMore = computed(() => products.value.length < (collection.value?.total ?? 0))

function reloadFromStart() {
  if (offset.value) offset.value = 0
  else collectionRequest.reload()
}

const sentinel = ref(null)
const sentinelVisible = useElementVisibility(sentinel)
watch([sentinelVisible, () => collectionRequest.loading, hasMore], ([visible, loading, more]) => {
  if (visible && more && !loading && !collectionRequest.error) offset.value = products.value.length
})

const pending = ref(new Map())

function isTicked(product) {
  return pending.value.get(product.name) ?? product.in_collection
}

function setTicked(product, ticked) {
  const next = new Map(pending.value)
  if (ticked === product.in_collection) next.delete(product.name)
  else next.set(product.name, ticked)
  pending.value = next
  saveSoon()
}

async function submitInBatches(action, itemTemplates) {
  for (let index = 0; index < itemTemplates.length; index += BULK_PRODUCT_LIMIT) {
    const batch = itemTemplates.slice(index, index + BULK_PRODUCT_LIMIT)
    if (!(await trySubmit(action, { item_templates: batch, collection: props.collectionId }))) return false
  }
  return true
}

async function saveBatch() {
  if (!pending.value.size) return
  const batch = new Map(pending.value)
  const added = [...batch].filter(([, ticked]) => ticked).map(([name]) => name)
  const removed = [...batch].filter(([, ticked]) => !ticked).map(([name]) => name)

  const saved = (await submitInBatches(removeAction, removed)) && (await submitInBatches(addAction, added))

  const next = new Map(pending.value)
  for (const [name, ticked] of batch) {
    if (next.get(name) === ticked) next.delete(name)
  }
  pending.value = next
  if (!saved) {
    reloadFromStart()
    return
  }
  for (const product of products.value) {
    if (batch.has(product.name)) product.in_collection = batch.get(product.name)
  }
  emit('changed')
}

let saveRun = Promise.resolve()
function savePending() {
  saveRun = saveRun.then(saveBatch)
  return saveRun
}
const saveSoon = useDebounceFn(savePending, SAVE_DELAY)

const closing = ref(false)

async function close() {
  closing.value = true
  try {
    await savePending()
  } finally {
    closing.value = false
  }
  open.value = false
}

const editingTitle = ref(false)
const draftTitle = ref('')
const titleInput = ref(null)

async function startRename() {
  draftTitle.value = title.value
  editingTitle.value = true
  await nextTick()
  titleInput.value?.select()
}

async function commitTitle() {
  if (!editingTitle.value) return
  editingTitle.value = false
  const value = draftTitle.value.trim()
  if (!value || value === title.value) return
  if (!(await trySubmit(renameAction, { collection: props.collectionId, title: value }))) return
  renamedTitle.value = value
  toast.success(__('Renamed to "{0}"', [value]))
  emit('changed')
}

</script>

<template>
  <DialogShell
    :open="open"
    :title="title"
    size="2xl"
    focus-body
    :dismissible="!editingTitle"
    :close-disabled="closing"
    @update:open="(value) => (value ? (open = true) : close())"
    @close="close"
  >
    <template #title>
      <div class="flex min-w-0 flex-1 items-center gap-1">
        <input
          v-if="editingTitle"
          ref="titleInput"
          v-model="draftTitle"
          class="-ms-1.5 min-w-0 flex-1 rounded-4 border-0 bg-surface-gray-2 px-1.5 py-0 text-2xl-semibold text-ink-gray-8 outline-none focus:ring-2 focus:ring-outline-gray-3"
          :aria-label="__('Title')"
          @keydown.enter.prevent="commitTitle"
          @keydown.esc.stop.prevent="editingTitle = false"
          @blur="commitTitle"
        />
        <DialogTitle v-if="editingTitle" class="sr-only">{{ title }}</DialogTitle>
        <template v-else>
          <DialogTitle
            class="-ms-1.5 min-w-0 cursor-text truncate rounded-4 px-1.5 text-2xl-semibold text-ink-gray-8 hover:bg-surface-gray-2"
            dir="auto"
            @click="collection && startRename()"
          >
            {{ title }}
          </DialogTitle>
          <Button v-if="collection" variant="ghost" icon="lucide-pencil" :aria-label="__('Rename')" @click="startRename" />
        </template>
      </div>
    </template>

    <SearchInput v-model="query" class="w-full" :placeholder="__('Search products')" />

    <div v-if="!collection && collectionRequest.loading" class="mt-3 space-y-2" aria-hidden="true">
      <div v-for="row in 5" :key="row" class="flex h-10 items-center gap-3">
        <Skeleton class="size-4 rounded-4" />
        <Skeleton class="size-8 rounded-4" />
        <Skeleton class="h-4 w-48 rounded-4" />
      </div>
    </div>

    <EmptyState
      v-else-if="collectionRequest.error && !products.length"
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
      <p v-if="!products.length && !collectionRequest.loading" class="py-6 text-center text-p-sm text-ink-gray-5">
        {{ query ? __('No products match “{0}”.', [query]) : __('No products yet.') }}
      </p>
      <div v-if="hasMore" ref="sentinel" class="flex h-12 items-center justify-center">
        <Spinner v-if="collectionRequest.loading" class="size-4 text-ink-gray-5" />
      </div>
    </template>
  </DialogShell>
</template>
