<script setup>
import { computed, ref, watch } from 'vue'
import { Checkbox } from 'frappe-ui'
import FormDialog from './FormDialog.vue'
import SearchInput from './SearchInput.vue'
import Thumb from './Thumb.vue'
import { useAdminRead } from '../data/api'
import { __ } from '../data/translation'

const props = defineProps({
  // Products already in the collection: listed but not pickable.
  taken: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
})
const open = defineModel('open', { type: Boolean, required: true })
const emit = defineEmits(['add'])

const query = ref('')
const picked = ref([])

const productsRequest = useAdminRead('catalog.get_products', {
  params: () => ({ search: query.value || undefined, page_length: 50 }),
  refetch: true,
  immediate: false,
})

watch(open, (isOpen) => {
  if (!isOpen) return
  query.value = ''
  picked.value = []
  productsRequest.reload()
})

const rows = computed(() => productsRequest.data?.products ?? [])
const takenSet = computed(() => new Set(props.taken))

function toggle(name, checked) {
  picked.value = checked ? [...picked.value, name] : picked.value.filter((value) => value !== name)
}

const primaryLabel = computed(() =>
  picked.value.length === 1 ? __('Add 1 product') : __('Add {0} products', [picked.value.length]),
)
</script>

<template>
  <FormDialog
    v-model:open="open"
    size="lg"
    :title="__('Add products')"
    :primary-label="primaryLabel"
    :primary-disabled="!picked.length"
    :reason="picked.length ? '' : __('Pick at least one product.')"
    :loading="loading"
    :dirty="picked.length > 0"
    @submit="emit('add', picked)"
  >
    <SearchInput v-model="query" class="w-full" :placeholder="__('Search products')" />
    <ul class="mt-3 divide-y divide-outline-gray-1">
      <li v-for="product in rows" :key="product.name">
        <label
          class="flex items-center gap-3 py-2"
          :class="takenSet.has(product.name) ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'"
        >
          <Checkbox
            :model-value="takenSet.has(product.name) || picked.includes(product.name)"
            :disabled="takenSet.has(product.name)"
            @update:model-value="(checked) => toggle(product.name, checked)"
          />
          <Thumb :image="product.image" />
          <span class="min-w-0 flex-1 truncate text-base text-ink-gray-8" dir="auto">{{ product.title }}</span>
          <span v-if="takenSet.has(product.name)" class="shrink-0 text-sm text-ink-gray-5">{{ __('Added') }}</span>
        </label>
      </li>
    </ul>
    <p v-if="!productsRequest.loading && !rows.length" class="py-6 text-center text-p-sm text-ink-gray-5">
      {{ query ? __('No products match “{0}”.', [query]) : __('No products yet.') }}
    </p>
  </FormDialog>
</template>
