<script setup>
/**
 * Pick attribute values (colors, sizes) from the ones this store already uses, or type
 * one it does not have yet and add it from the list's footer — catalog.create_product
 * appends anything new to the Item Attribute on the way in.
 */
import { computed, onScopeDispose, ref, watch } from 'vue'
import { Button, MultiSelect } from 'frappe-ui'
import SwatchDot from './SwatchDot.vue'
import { useAdminRead } from '../data/api'
import { bootValue } from '../data/boot.js'
import { sortBySize } from '../data/optionSizes'
import { englishSpelling, matchOptionsToQuery, sameName } from '../data/product'

const props = defineProps({
  attribute: { type: String, required: true },
  label: { type: String, required: true },
  placeholder: { type: String, default: '' },
  description: { type: String, default: '' },
  required: { type: Boolean, default: false },
  suggestedValues: { type: Array, default: () => [] },
  isNew: { type: Boolean, default: false },
})

const selected = defineModel({ type: Array, required: true })

// Surfaced so the host dialog can stand down from outside-dismissal while this popover owns the click.
const open = defineModel('open', { type: Boolean, default: false })

// frappe-ui's MultiSelect prevents its popover's unmount autofocus and returns focus nowhere, so
// Escape left focus on <body> and the next Tab went nowhere inside the dialog. Once the list has
// closed, focus that is on nothing goes back to the trigger through MultiSelect's own focus(). Focus
// the merchant moved by clicking another control is somewhere, so it is left there. A frame later,
// because the list (and the search input that held focus) is removed on the render after the close.
// ponytail: drop this once frappe-ui's MultiSelect returns focus on Escape (council v10 upstream diff).
const picker = ref(null)
watch(open, (isOpen) => {
  if (isOpen) return
  requestAnimationFrame(() => {
    const active = document.activeElement
    if (!active || active === document.body) picker.value?.focus({ preventScroll: true })
  })
})

const emit = defineEmits(['values'])

const valuesRequest = useAdminRead('catalog.get_attribute_values', {
  params: () => ({ attribute: props.attribute }),
  immediate: !props.isNew,
  refetch: !props.isNew,
})

watch(
  () => valuesRequest.data,
  (values) => emit('values', values ?? []),
)

// A value the owner types lives only in this picker until the product is created, so it is held here.
const addedValues = ref([])
const query = ref('')

watch(
  () => props.attribute,
  () => {
    addedValues.value = []
  },
)

const defaultSwatches = bootValue('default_swatches', { attribute: '', colors: {} })
const isColour = computed(() => sameName(props.attribute, defaultSwatches.attribute))
const defaultColour = (value) => (isColour.value ? defaultSwatches.colors[value.trim().toLowerCase()] : undefined)

const options = computed(() => {
  const known = (valuesRequest.data ?? []).map((entry) => ({
    label: entry.value,
    value: entry.value,
    color: entry.color || (entry.image ? undefined : defaultColour(entry.value)),
    image: entry.image,
  }))
  const knownValues = new Set(known.map((option) => englishSpelling.fold(option.value)))
  const addedByFold = new Map()
  for (const value of [...addedValues.value, ...selected.value, ...props.suggestedValues]) {
    const folded = englishSpelling.fold(value)
    if (!knownValues.has(folded) && !addedByFold.has(folded)) addedByFold.set(folded, value)
  }
  const added = [...addedByFold.values()]
  const respellable = new Set(props.suggestedValues.filter((value) => !selected.value.includes(value)))
  return sortBySize(
    [
      ...known,
      ...added.map((value) => ({ label: value, value, color: defaultColour(value), respell: respellable.has(value) })),
    ],
    (option) => option.value,
  )
})
const shownOptions = computed(() => matchOptionsToQuery(options.value, query.value, selected.value))

// ERPNext matches attribute values case-insensitively, so "red" beside "Red" would add nothing new.
function canAdd(query) {
  const typed = query.trim()
  return Boolean(typed) && !shownOptions.value.some((option) => englishSpelling.fold(option.value) === englishSpelling.fold(typed))
}

function addTypedValue() {
  if (!canAdd(query.value)) return
  const typed = query.value.trim()
  addedValues.value.push(typed)
  selected.value = [...selected.value, typed]
  query.value = ''
}

const footer = ref(null)
function addOnEnter(event) {
  if (event.key !== 'Enter' || event.isComposing) return
  const popover = footer.value?.closest('[data-slot="content-body"]')
  if (!popover?.contains(event.target) || popover.querySelector('[data-highlighted]') || !canAdd(query.value)) return
  event.preventDefault()
  event.stopPropagation()
  addTypedValue()
}
watch(open, (isOpen) =>
  isOpen ? document.addEventListener('keydown', addOnEnter, true) : document.removeEventListener('keydown', addOnEnter, true),
)
onScopeDispose(() => document.removeEventListener('keydown', addOnEnter, true))
</script>

<template>
  <MultiSelect
    ref="picker"
    v-model="selected"
    v-model:open="open"
    v-model:query="query"
    :label="props.label"
    :placeholder="props.placeholder"
    :description="props.description"
    :required="props.required"
    :options="shownOptions"
    :filterable="false"
    :loading="valuesRequest.loading"
  >
    <template #summary="{ summary, selectedOptions }">
      <span v-if="selectedOptions.length && isColour" class="flex min-w-0 items-center gap-x-2.5 overflow-hidden">
        <span v-for="option in selectedOptions" :key="option.value" class="inline-flex shrink-0 items-center gap-1.5">
          <SwatchDot :color="option.color" :image="option.image" size="xs" />{{ option.label }}
        </span>
      </span>
      <template v-else>{{ selectedOptions.length ? selectedOptions.map((option) => option.label).join(', ') : summary }}</template>
    </template>
    <template #item-prefix="{ item }">
      <SwatchDot v-if="isColour || item.color || item.image" :color="item.color" :image="item.image" size="sm" />
    </template>
    <!-- Replaces frappe-ui's Clear All / Select All row: a size list is picked, never bulk-selected. -->
    <template #footer="{ clear }">
      <div v-if="canAdd(query) || selected.length" ref="footer" class="border-t border-outline-gray-1 p-1.5">
        <Button
          v-if="canAdd(query)"
          class="w-full justify-start"
          variant="ghost"
          icon-left="lucide-plus"
          :label="__('Add “{0}”', [query.trim()])"
          @click="addTypedValue"
        />
        <Button v-else variant="ghost" size="sm" :label="__('Clear')" @click="clear" />
      </div>
    </template>
  </MultiSelect>
</template>

