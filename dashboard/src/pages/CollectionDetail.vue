<script setup>
import { computed, ref, watch } from 'vue'
import { Badge, Breadcrumbs, Button, Dropdown, Skeleton, toast } from 'frappe-ui'
import Draggable from 'vuedraggable'
import { useRoute, useRouter } from 'vue-router'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import EmptyState from '../components/EmptyState.vue'
import Thumb from '../components/Thumb.vue'
import AddCollectionProductsDialog from '../components/AddCollectionProductsDialog.vue'
import { useAdminRead, useAdminAction, trySubmit } from '../data/api'
import { errorMessage } from '../data/errors'
import { __ } from '../data/translation'
import { productRoute } from '../ia/routes'
import { askConfirm, askValue } from '../utils/confirmDialog'
import { useIsMobile } from '../utils/useIsMobile'

const route = useRoute()
const router = useRouter()
const isMobile = useIsMobile()

const collectionRequest = useAdminRead('catalog.get_collection_detail', {
  params: () => ({ collection: route.params.id }),
  refetch: true,
})
const addAction = useAdminAction('catalog.add_products_to_collection')
const removeAction = useAdminAction('catalog.remove_products_from_collection')
const orderAction = useAdminAction('catalog.save_collection_order')
const renameAction = useAdminAction('catalog.rename_collection')
const deleteAction = useAdminAction('catalog.delete_collection')

const collection = computed(() => collectionRequest.data)
const title = computed(() => collection.value?.title ?? __('Collection'))

// Draggable needs an array it may reorder in place; a reload replaces it with the server's order.
const products = ref([])
watch(
  () => collectionRequest.data?.products,
  (list) => (products.value = [...(list ?? [])]),
  { immediate: true },
)

const breadcrumbs = computed(() => [
  ...(isMobile.value ? [] : [{ label: __('Collections'), route: '/collections' }]),
  { label: title.value },
])

async function saveOrder() {
  if (await trySubmit(orderAction, { collection: route.params.id, item_templates: products.value.map((row) => row.name) })) return
  collectionRequest.reload()
}

function shift(index, offset) {
  const target = index + offset
  if (target < 0 || target >= products.value.length) return
  const next = [...products.value]
  next.splice(target, 0, next.splice(index, 1)[0])
  products.value = next
  saveOrder()
}

const pickerOpen = ref(false)

async function addProducts(itemTemplates) {
  if (!(await trySubmit(addAction, { item_templates: itemTemplates, collection: route.params.id }))) return
  const added = addAction.data.updated.length
  toast.success(added === 1 ? __('1 product added') : __('{0} products added', [added]))
  pickerOpen.value = false
  collectionRequest.reload()
}

async function removeProduct(product) {
  if (!(await trySubmit(removeAction, { item_templates: [product.name], collection: route.params.id }))) return
  toast.success(__('"{0}" removed from {1}', [product.title, title.value]))
  collectionRequest.reload()
}

function renameCollection() {
  askValue({
    title: __('Rename collection'),
    label: __('Title'),
    value: collection.value.title,
    confirmLabel: __('Rename'),
    submit: async (value) => {
      if (!(await trySubmit(renameAction, { collection: route.params.id, title: value.trim() }))) return false
      toast.success(__('Renamed to "{0}"', [value.trim()]))
      collectionRequest.reload()
      return true
    },
  })
}

async function deleteCollection() {
  const count = products.value.length
  const confirmed = await askConfirm({
    title: __('Delete "{0}"?', [title.value]),
    message: count
      ? __('Its {0} products stay in your store and keep their other collections.', [count])
      : __('Shoppers following a link to this collection will see no products.'),
    confirmLabel: __('Delete collection'),
    cancelLabel: __('Cancel'),
  })
  if (!confirmed || !(await trySubmit(deleteAction, { collection: route.params.id }))) return
  toast.success(__('"{0}" deleted', [title.value]))
  router.replace('/collections')
}

const moreActions = computed(() => [
  { label: __('Rename'), icon: 'lucide-pencil', onClick: renameCollection },
  {
    group: __('Danger'),
    options: [{ label: __('Delete'), icon: 'lucide-trash-2', theme: 'red', onClick: deleteCollection }],
  },
])

function productCount(count) {
  return count === 1 ? __('1 product') : __('{0} products', [count])
}
</script>

<template>
  <AppPageHeader :title="title" back-to="/collections">
    <template #title>
      <Breadcrumbs class="min-w-0" :items="breadcrumbs" />
    </template>
    <template v-if="collection" #actions>
      <Dropdown :options="moreActions">
        <Button icon="lucide-ellipsis" :aria-label="__('More actions')" />
      </Dropdown>
      <Button :label="__('Add products')" icon-left="lucide-plus" variant="solid" theme="gray" @click="pickerOpen = true" />
    </template>
  </AppPageHeader>

  <PageBody width="wide">
    <div v-if="collectionRequest.loading && !collection" class="mt-3 space-y-2" aria-hidden="true">
      <div v-for="row in 4" :key="row" class="flex h-10 items-center gap-3">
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

    <template v-else-if="collection">
      <div class="mt-3 flex flex-wrap items-center gap-2 text-p-sm text-ink-gray-5">
        <span class="tabular-nums">{{ productCount(products.length) }}</span>
        <Badge v-if="collection.category" variant="subtle" theme="gray" :label="__('Category: {0}', [collection.category])" />
        <span v-if="products.length > 1" class="max-sm:hidden">{{ __('Drag to set the order shoppers see.') }}</span>
      </div>

      <EmptyState
        v-if="!products.length"
        icon="lucide-package"
        :title="__('No products in this collection')"
        :description="__('Add products to show them here.')"
      >
        <Button variant="subtle" theme="gray" :label="__('Add products')" @click="pickerOpen = true" />
      </EmptyState>

      <Draggable
        v-else
        v-model="products"
        item-key="name"
        tag="ul"
        class="mt-2 divide-y divide-outline-gray-1 border-y border-outline-gray-1"
        handle="[data-drag-handle]"
        ghost-class="opacity-50"
        :animation="150"
        @end="saveOrder"
      >
        <template #item="{ element: product, index }">
          <li class="flex items-center gap-2 bg-surface-base py-2">
            <Button
              data-drag-handle
              class="cursor-grab touch-none"
              variant="ghost"
              icon="lucide-grip-vertical"
              :aria-label="__('Move {0}', [product.title])"
              aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"
              @keydown.alt.up.prevent="shift(index, -1)"
              @keydown.alt.down.prevent="shift(index, 1)"
            />
            <RouterLink :to="productRoute(product.name)" class="flex min-w-0 flex-1 items-center gap-2.5">
              <Thumb :image="product.image" />
              <span class="min-w-0">
                <span class="block truncate text-base text-ink-gray-8 hover:underline" dir="auto">{{ product.title }}</span>
                <span class="block truncate text-sm text-ink-gray-5">{{ product.category }}</span>
              </span>
            </RouterLink>
            <Badge v-if="product.disabled" variant="subtle" theme="gray" :label="__('Archived')" />
            <Button
              variant="ghost"
              icon="lucide-x"
              :aria-label="__('Remove {0}', [product.title])"
              :loading="removeAction.loading"
              @click="removeProduct(product)"
            />
          </li>
        </template>
      </Draggable>
    </template>
  </PageBody>

  <AddCollectionProductsDialog
    v-model:open="pickerOpen"
    :taken="products.map((product) => product.name)"
    :loading="addAction.loading"
    @add="addProducts"
  />
</template>
