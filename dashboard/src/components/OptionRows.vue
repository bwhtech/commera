<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Button, ErrorMessage, Select } from 'frappe-ui'
import Draggable from 'vuedraggable'
import { useAdminRead } from '../data/api'
import { MAX_PRODUCT_OPTIONS, moveOptionRow, moveOptionRowFirst, variantLimitError } from '../data/optionSizes'
import { PLACEHOLDER_ATTRIBUTE, limitOptionNames, mergeOptionNames, sameName } from '../data/product'
import { storeExamples } from '../data/categoryExamples'
import { __ } from '../data/translation'
import { prefersReducedMotion } from '../utils/reveal'
import AddOptionPicker from './AddOptionPicker.vue'
import AttributeMultiSelect from './AttributeMultiSelect.vue'

const ROW_EASING = 'cubic-bezier(0.23, 1, 0.32, 1)'

const props = defineProps({
  lockedFirst: { type: Boolean, default: false },
  reorderable: { type: Boolean, default: false },
  summary: { type: String, default: '' },
  suggestedOptions: { type: Array, default: () => [] },
  suggestedFor: { type: String, default: '' },
})

const rows = defineModel({ type: Array, required: true })

const pickerOpen = defineModel('pickerOpen', { type: Boolean, default: false })
const attributeMenuOpen = ref(false)
watch(
  () => attributeMenuOpen.value || rows.value.some((row) => row.open),
  (open) => (pickerOpen.value = open),
)

const attributesRequest = useAdminRead('catalog.get_attributes')
const taxonomyNamesRequest = useAdminRead('catalog.get_taxonomy_option_names', { immediate: false })
watch(attributeMenuOpen, (isOpen) => isOpen && !taxonomyNamesRequest.isFinished && taxonomyNamesRequest.reload())
const canAddOption = computed(() => rows.value.length < MAX_PRODUCT_OPTIONS)

const rowElements = {}
const leavingAttributes = new Set()

async function addOptionRow(attribute, isNew = false) {
  if (!canAddOption.value || rows.value.some((row) => sameName(row.attribute, attribute))) return
  rows.value.push({ attribute, values: [], open: false, isNew })
  attributeMenuOpen.value = false
  await nextTick()
  const entering = prefersReducedMotion()
    ? { opacity: [0, 1] }
    : { gridTemplateRows: ['0fr', '1fr'], opacity: [0, 1], transform: ['scale(0.97)', 'none'] }
  rowElements[attribute]?.animate(entering, { duration: 200, easing: ROW_EASING })
}

async function removeOptionRow(attribute) {
  if (leavingAttributes.has(attribute)) return
  leavingAttributes.add(attribute)
  const leaving = prefersReducedMotion()
    ? { opacity: 0 }
    : { gridTemplateRows: '0fr', opacity: 0, transform: 'scale(0.97)' }
  await rowElements[attribute]?.animate(leaving, { duration: 150, easing: ROW_EASING, fill: 'forwards' }).finished
  leavingAttributes.delete(attribute)
  const index = rows.value.findIndex((row) => row.attribute === attribute)
  if (index >= 0) rows.value.splice(index, 1)
}

const canReorder = computed(() => props.reorderable && rows.value.length > 1)
const handleElements = {}

async function shiftOptionRow(index, offset) {
  const { attribute } = rows.value[index]
  rows.value = moveOptionRow(rows.value, index, index + offset)
  await nextTick()
  handleElements[attribute]?.$el?.focus()
}

const groupByOptions = computed(() => rows.value.map((row) => ({ label: row.attribute, value: row.attribute })))

function groupBy(attribute) {
  rows.value = moveOptionRowFirst(rows.value, attribute)
}

const isPicked = (name) => rows.value.some((row) => sameName(row.attribute, name))
const attributeNames = computed(() => (attributesRequest.data ?? []).map((attribute) => attribute.name))
const shownAttributes = computed(() =>
  (attributesRequest.data ?? [])
    .filter((attribute) => (attribute.is_option || attribute.name === 'Size') && !isPicked(attribute.name))
    .map((attribute) => attribute.name),
)
const allOptionNames = computed(() =>
  mergeOptionNames(shownAttributes.value, taxonomyNamesRequest.data ?? [], attributeNames.value).filter(
    (name) => !isPicked(name),
  ),
)
const hiddenAttribute = (query) =>
  attributeNames.value.find((name) => sameName(name, query) && !allOptionNames.value.includes(name) && !isPicked(name))

const existingAttribute = (name) => attributeNames.value.find((each) => sameName(each, name))
const suggestedNames = computed(() =>
  props.suggestedOptions.map((option) => existingAttribute(option.name) ?? option.name).filter((name) => !isPicked(name)),
)
const isSuggested = (name) => suggestedNames.value.some((suggested) => sameName(suggested, name))
const suggestedValues = (attribute) =>
  props.suggestedOptions.find((option) => sameName(option.name, attribute))?.values ?? []

const QUICK_OPTION_COUNT = 3
const quickAttributes = computed(() => {
  if (rows.value.length) return canAddOption.value ? suggestedNames.value.slice(0, QUICK_OPTION_COUNT) : []
  const preferred = ['Color', 'Size', storeExamples.optionName].filter((name) => shownAttributes.value.includes(name))
  return [...new Set([...suggestedNames.value, ...preferred, ...shownAttributes.value])].slice(0, QUICK_OPTION_COUNT)
})

const searchOptions = (names) => [
  ...names.map((name) => ({ label: name, value: name })),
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
    onClick: ({ query }) => addOptionRow(query.trim(), true),
  },
]

const TAXONOMY_OPTION_LIMIT = 100
const optionQuery = ref('')

function getAttributeOptions(excluded = []) {
  const suggested = suggestedNames.value.filter((name) => !excluded.includes(name))
  const others = searchOptions(
    limitOptionNames(
      allOptionNames.value.filter((name) => !excluded.includes(name) && !isSuggested(name)),
      { query: optionQuery.value, storeNames: shownAttributes.value, limit: TAXONOMY_OPTION_LIMIT },
    ),
  )
  if (!suggested.length) return others
  return [
    {
      key: 'suggested',
      group: __('Suggested for {0}', [props.suggestedFor]),
      options: suggested.map((name) => ({ label: name, value: name })),
    },
    { key: 'all', group: __('All options'), options: others },
  ]
}

const attributeOptions = computed(() => getAttributeOptions())
const otherAttributeOptions = computed(() => getAttributeOptions(quickAttributes.value))

function pickOption(name) {
  const existing = existingAttribute(name)
  if (existing) addOptionRow(existing)
  else addOptionRow(name, true)
}

const attributesLoading = computed(() => attributesRequest.loading && !attributesRequest.data)

const limitError = computed(() => variantLimitError(rows.value))
</script>

<template>
  <div :class="rows.length ? 'space-y-4' : 'space-y-3'">
    <p v-if="!rows.length" class="text-p-sm text-ink-gray-6">
      {{ __('Sold as one item. Add an option if it comes in more than one color, size or style.') }}
    </p>
    <div v-else>
      <Transition
        enter-active-class="transition-[grid-template-rows,opacity,transform] duration-200 ease-out-strong motion-reduce:transition-opacity"
        enter-from-class="grid-rows-[0fr] scale-[0.97] opacity-0 motion-reduce:scale-100"
        leave-active-class="transition-[grid-template-rows,opacity,transform] duration-150 ease-out-strong motion-reduce:transition-opacity"
        leave-to-class="grid-rows-[0fr] scale-[0.97] opacity-0 motion-reduce:scale-100"
      >
        <div v-if="canReorder" class="grid grid-rows-[1fr]">
          <div class="-mx-2 -mt-1 min-h-0 overflow-hidden px-2 pt-1">
            <div class="flex items-center gap-2 pb-4">
              <span class="text-p-sm text-ink-gray-6">{{ __('Group by') }}</span>
              <Select
                :model-value="rows[0].attribute"
                :options="groupByOptions"
                :aria-label="__('Group by')"
                @update:model-value="groupBy"
              />
            </div>
          </div>
        </div>
      </Transition>

      <Draggable
        v-model="rows"
        item-key="attribute"
        class="-mt-4"
        handle="[data-drag-handle]"
        ghost-class="opacity-50"
        :animation="150"
        :disabled="!canReorder"
      >
        <template #item="{ element: row, index }">
          <div :ref="(element) => (rowElements[row.attribute] = element)" class="grid grid-rows-[1fr]">
            <div class="-mx-2 -mb-1 min-h-0 overflow-hidden px-2 pb-1">
              <div class="flex items-end gap-2 pt-4">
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
                  :is-new="row.isNew"
                  :suggested-values="suggestedValues(row.attribute)"
                  :label="row.attribute"
                  :placeholder="__('Pick or type a {0}', [row.attribute.toLowerCase()])"
                />
                <Button
                  v-if="!(lockedFirst && index === 0)"
                  variant="ghost"
                  icon="lucide-x"
                  :aria-label="__('Remove {0}', [row.attribute])"
                  @click="removeOptionRow(row.attribute)"
                />
              </div>
            </div>
          </div>
        </template>
      </Draggable>
    </div>

    <div v-if="!rows.length || quickAttributes.length">
      <p v-if="rows.length" class="mb-1.5 text-p-sm text-ink-gray-5">{{ __('Suggested for {0}', [suggestedFor]) }}</p>
      <div class="flex flex-wrap gap-1.5">
        <Button
          v-for="name in quickAttributes"
          :key="name"
          icon-left="lucide-plus"
          :label="name"
          @click="pickOption(name)"
        />
        <AddOptionPicker
          v-model:open="attributeMenuOpen"
          v-model:query="optionQuery"
          icon="lucide-search"
          :label="quickAttributes.length ? __('Other') : ''"
          :options="otherAttributeOptions"
          :loading="attributesLoading"
          @pick="pickOption"
        />
      </div>
    </div>
    <div v-else-if="canAddOption" class="-ms-2">
      <AddOptionPicker
        v-model:open="attributeMenuOpen"
        v-model:query="optionQuery"
        variant="ghost"
        :options="attributeOptions"
        :loading="attributesLoading"
        @pick="pickOption"
      />
    </div>

    <ErrorMessage v-if="limitError" :message="limitError" />
    <p v-else-if="rows.length && props.summary" class="text-p-sm text-ink-gray-7 tabular-nums">{{ props.summary }}</p>
  </div>
</template>
