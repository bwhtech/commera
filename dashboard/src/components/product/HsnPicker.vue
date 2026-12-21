<script setup>
import { computed, onScopeDispose, ref, watch } from 'vue'
import { Combobox } from 'frappe-ui'
import { useAdminRead } from '../../data/api'
import { __ } from '../../data/translation'

const props = defineProps({
  modelValue: { type: String, default: '' },
  labelText: { type: String, default: '' },
  hint: { type: String, default: '' },
  suggestions: { type: Array, default: () => [] },
  required: { type: Boolean, default: false },
  warning: { type: String, default: '' },
  error: { type: String, default: '' },
  fill: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue'])

const open = ref(false)
const query = ref('')
const searchText = ref('')
const searchRequest = useAdminRead('taxes.search_hsn_codes', {
  params: () => ({ query: searchText.value, hint: props.hint }),
  immediate: false,
  quiet: true,
})

function searchCodes() {
  searchText.value = query.value.trim()
  searchRequest.reload()
}

let searchTimer = null
watch(query, () => {
  clearTimeout(searchTimer)
  if (open.value) searchTimer = setTimeout(searchCodes, 180)
})
onScopeDispose(() => clearTimeout(searchTimer))

watch(open, (isOpen) => {
  if (!isOpen) {
    query.value = ''
    return
  }
  searchCodes()
})

const searching = computed(() => searchRequest.loading || query.value.trim() !== searchText.value)

const picked = ref(null)
const displayedLabel = computed(() => {
  if (!props.modelValue) return ''
  if (picked.value?.code === props.modelValue) return picked.value.label
  const fromSuggestions = props.suggestions.find((row) => row.code === props.modelValue)
  if (fromSuggestions) return fromSuggestions.label
  const fromResults = (searchRequest.data?.results ?? []).find((row) => row.code === props.modelValue)
  return fromResults?.label || props.labelText || ''
})

const options = computed(() => {
  if (searchRequest.error) return []
  const rows = query.value.trim() ? (searchRequest.data?.results ?? []) : (searchRequest.data?.results ?? props.suggestions)
  const items = rows.map((row) => ({
    label: row.label || row.code,
    value: row.code,
    code: row.code,
  }))
  if (props.modelValue && !query.value.trim() && !items.some((row) => row.value === props.modelValue)) {
    items.unshift({
      label: displayedLabel.value || props.modelValue,
      value: props.modelValue,
      code: props.modelValue,
    })
  }
  return items
})

const emptyMessage = computed(() =>
  searchRequest.error ? __('Could not load HSN / SAC codes.') : __('No matching HSN / SAC codes'),
)

const triggerTitle = computed(() =>
  props.modelValue && displayedLabel.value ? `${props.modelValue} · ${displayedLabel.value}` : props.modelValue || '',
)

function pickValue(value) {
  if (!value) return
  picked.value = options.value.find((row) => row.value === value)
  emit('update:modelValue', value)
  open.value = false
}
</script>

<template>
  <!-- min-w-0: long HSN descriptions must stay inside the narrow right rail rather than overflowing it. -->
  <div class="min-w-0 w-full space-y-2">
    <div class="flex items-center justify-between gap-2">
      <span class="text-sm text-ink-gray-6">
        {{ __('HSN / SAC code') }}<span v-if="required" class="text-ink-red-7"> *</span>
      </span>
      <button
        v-if="modelValue && !required"
        type="button"
        class="text-xs text-ink-gray-6 transition-colors hover:text-ink-gray-9 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
        @click="emit('update:modelValue', '')"
      >
        {{ __('Clear') }}
      </button>
    </div>

    <Combobox
      v-model:open="open"
      v-model:query="query"
      :model-value="modelValue || null"
      :options="options"
      :placeholder="__('Search HSN code or product type')"
      :filterable="false"
      :loading="searching"
      :empty-text="emptyMessage"
      :align="fill ? 'start' : 'end'"
      @update:model-value="pickValue"
    >
      <template #trigger="{ open: isOpen, disabled }">
        <button
          type="button"
          :disabled="disabled"
          :data-state="isOpen ? 'open' : 'closed'"
          :aria-label="__('HSN / SAC code')"
          :aria-invalid="Boolean(error) || undefined"
          :title="triggerTitle"
          class="relative flex h-7 w-full min-w-0 items-center gap-2 rounded-4 border bg-surface-gray-2 px-2 text-start text-base text-ink-gray-8 transition-[background-color,border-color,box-shadow] duration-150 hover:border-outline-elevation-2 hover:bg-surface-gray-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 max-sm:h-10"
          :class="
            error
              ? 'border-outline-red-3'
              : warning
                ? 'border-outline-amber-3'
                : isOpen
                  ? 'border-outline-gray-4 bg-surface-gray-3'
                  : 'border-transparent'
          "
        >
          <span class="min-w-0 flex-1 truncate">
            <span v-if="modelValue" class="font-medium text-ink-gray-9">{{ modelValue }}</span>
            <span v-else class="text-ink-gray-4">{{ __('Select HSN / SAC') }}</span>
          </span>
          <span
            :class="[
              'lucide-chevron-down size-4 shrink-0 text-ink-gray-4 transition-transform duration-200 motion-reduce:transition-none',
              isOpen && 'rotate-180',
            ]"
            aria-hidden="true"
          />
        </button>
      </template>

      <template #item-label="{ item }">
        <div
          :class="[
            'flex min-w-0 flex-col gap-0.5 py-0.5 leading-snug',
            fill ? 'w-[calc(var(--reka-combobox-trigger-width)-2rem)]' : 'w-56 sm:w-60',
          ]"
        >
          <span class="font-medium text-ink-gray-9 tabular-nums">{{ item.code }}</span>
          <span class="whitespace-normal text-sm text-ink-gray-6 line-clamp-2">{{ item.label }}</span>
        </div>
      </template>
    </Combobox>

    <p v-if="error" class="text-xs text-ink-red-7" role="alert">{{ error }}</p>
    <p v-else-if="warning" class="text-xs text-ink-amber-7">{{ warning }}</p>
    <p v-else-if="displayedLabel" class="text-xs leading-snug text-ink-gray-6">{{ displayedLabel }}</p>
  </div>
</template>
