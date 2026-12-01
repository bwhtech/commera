<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Button, ErrorMessage } from 'frappe-ui'
import Draggable from 'vuedraggable'
import { toastUnlessDuplicate, trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { MAX_PRODUCT_OPTIONS, moveOptionRow, variantLimitError } from '../data/optionSizes'
import { PLACEHOLDER_ATTRIBUTE, sameName } from '../data/product'
import { __ } from '../data/translation'
import AddOptionPicker from './AddOptionPicker.vue'
import AttributeMultiSelect from './AttributeMultiSelect.vue'
import EmptyState from './EmptyState.vue'

const props = defineProps({
  lockedFirst: { type: Boolean, default: false },
  reorderable: { type: Boolean, default: false },
  summary: { type: String, default: '' },
})

const rows = defineModel({ type: Array, required: true })

const pickerOpen = defineModel('pickerOpen', { type: Boolean, default: false })
const attributeMenuOpen = ref(false)
watch(
  () => attributeMenuOpen.value || rows.value.some((row) => row.open),
  (open) => (pickerOpen.value = open),
)

const attributesRequest = useAdminRead('catalog.get_attributes')
const canAddOption = computed(() => rows.value.length < MAX_PRODUCT_OPTIONS)

function addOptionRow(attribute) {
  if (!canAddOption.value || rows.value.some((row) => sameName(row.attribute, attribute))) return
  rows.value.push({ attribute, values: [], open: false })
  attributeMenuOpen.value = false
}

function removeOptionRow(index) {
  rows.value.splice(index, 1)
}

const canReorder = computed(() => props.reorderable && rows.value.length > 1)
const handleElements = {}

async function shiftOptionRow(index, offset) {
  const { attribute } = rows.value[index]
  rows.value = moveOptionRow(rows.value, index, index + offset)
  await nextTick()
  handleElements[attribute]?.$el?.focus()
}

const isPicked = (name) => rows.value.some((row) => sameName(row.attribute, name))
const attributeNames = computed(() => (attributesRequest.data ?? []).map((attribute) => attribute.name))
const shownAttributes = computed(() =>
  (attributesRequest.data ?? [])
    .filter((attribute) => (attribute.is_option || attribute.name === 'Size') && !isPicked(attribute.name))
    .map((attribute) => attribute.name),
)
const hiddenAttribute = (query) =>
  attributeNames.value.find((name) => sameName(name, query) && !shownAttributes.value.includes(name) && !isPicked(name))

const attributeOptions = computed(() => [
  ...shownAttributes.value.map((name) => ({ label: name, value: name })),
  {
    type: 'custom',
    key: 'use-attribute',
    label: __('Use option'),
    slot: 'use',
    condition: ({ query }) => Boolean(hiddenAttribute(query)),
    onClick: ({ query }) => addOptionRow(hiddenAttribute(query)),
  },
  {
    type: 'custom',
    key: 'create-attribute',
    label: __('Create option'),
    slot: 'create',
    icon: 'lucide-plus',
    condition: ({ query }) =>
      Boolean(query.trim()) && ![...attributeNames.value, PLACEHOLDER_ATTRIBUTE].some((name) => sameName(name, query)),
    onClick: ({ query }) => createAttribute(query.trim()),
  },
])

const createAttributeAction = useAdminAction('catalog.create_attribute', { quiet: true, onError: toastUnlessDuplicate })

async function createAttribute(name) {
  if (createAttributeAction.loading) return
  const created = await trySubmit(createAttributeAction, { name })
  if (!created && createAttributeAction.error?.type !== 'DuplicateEntryError') return
  await attributesRequest.reload()
  const existing = created ? createAttributeAction.data.name : attributeNames.value.find((each) => sameName(each, name))
  if (existing) addOptionRow(existing)
}

const attributesLoading = computed(() => attributesRequest.loading && !attributesRequest.data)

const limitError = computed(() => variantLimitError(rows.value))
</script>

<template>
  <EmptyState
    v-if="!rows.length"
    compact
    icon="lucide-list-plus"
    :title="__('No options yet')"
    :description="__('Add options like color or storage, up to {0}.', [MAX_PRODUCT_OPTIONS])"
  >
    <AddOptionPicker
      v-model:open="attributeMenuOpen"
      class="mt-1.5"
      :options="attributeOptions"
      :loading="attributesLoading"
      @pick="addOptionRow"
    />
  </EmptyState>

  <div v-else class="space-y-4">
    <Draggable
      v-model="rows"
      item-key="attribute"
      class="space-y-4"
      handle="[data-drag-handle]"
      ghost-class="opacity-50"
      :animation="150"
      :disabled="!canReorder"
    >
      <template #item="{ element: row, index }">
        <div class="flex items-end gap-2" :class="index > 0 && 'ms-7 border-s border-outline-gray-2 ps-3'">
          <Button
            v-if="canReorder"
            :ref="(handle) => (handleElements[row.attribute] = handle)"
            data-drag-handle
            class="-ms-2 cursor-grab touch-none"
            variant="ghost"
            icon="lucide-grip-vertical"
            :aria-label="__('Move {0}', [row.attribute])"
            aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"
            @keydown.alt.up.prevent="shiftOptionRow(index, -1)"
            @keydown.alt.down.prevent="shiftOptionRow(index, 1)"
          />
          <AttributeMultiSelect
            v-model="row.values"
            v-model:open="row.open"
            class="min-w-0 flex-1"
            :attribute="row.attribute"
            :label="row.attribute"
            :placeholder="__('Pick or type a {0}', [row.attribute.toLowerCase()])"
          />
          <Button
            v-if="!(lockedFirst && index === 0)"
            variant="ghost"
            icon="lucide-x"
            :aria-label="__('Remove {0}', [row.attribute])"
            @click="removeOptionRow(index)"
          />
        </div>
      </template>
    </Draggable>

    <AddOptionPicker
      v-if="canAddOption"
      v-model:open="attributeMenuOpen"
      class="-ms-2"
      variant="ghost"
      :options="attributeOptions"
      :loading="attributesLoading"
      @pick="addOptionRow"
    />

    <ErrorMessage v-if="limitError" :message="limitError" />
    <p v-else-if="props.summary" class="text-p-sm text-ink-gray-7 tabular-nums">{{ props.summary }}</p>
  </div>
</template>
