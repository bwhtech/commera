<script setup>
/**
 * Pick attribute values (colors, sizes) from the ones this store already uses, or type
 * one it does not have yet and add it from the list's footer — catalog.create_product
 * appends anything new to the Item Attribute on the way in.
 */
import { computed, nextTick, onScopeDispose, ref, watch } from 'vue'
import { Button, MultiSelect } from 'frappe-ui'
import ColorPicker from './ColorPicker.vue'
import SwatchDot from './SwatchDot.vue'
import { useAdminRead } from '../data/api'
import { bootValue } from '../data/boot.js'
import { sortBySize } from '../data/optionSizes'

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
const colors = defineModel('colors', { type: Object, default: () => ({}) })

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
const isColour = computed(() => props.attribute === defaultSwatches.attribute)
const defaultColour = (value) => (isColour.value ? defaultSwatches.colors[value.trim().toLowerCase()] : undefined)

const options = computed(() => {
  const known = (valuesRequest.data ?? []).map((entry) => ({
    label: entry.value,
    value: entry.value,
    color: entry.color || (entry.image ? undefined : defaultColour(entry.value)),
    image: entry.image,
  }))
  const knownValues = new Set(known.map((option) => option.value.toLowerCase()))
  const added = [...new Set([...addedValues.value, ...selected.value, ...props.suggestedValues])].filter(
    (value) => !knownValues.has(value.toLowerCase()),
  )
  const entries = [...known, ...added.map((value) => ({ label: value, value, color: defaultColour(value) }))].map((option) =>
    isColour.value && !option.color && !option.image
      ? { ...option, color: colors.value[option.value], canPickColour: true }
      : option,
  )
  const sorted = sortBySize(entries, (option) => option.value)
  if (props.attribute !== 'Size' || !props.suggestedValues.some((value) => ['S', 'M', 'L'].includes(value))) return sorted
  const apparel = ['XXS', 'XS', 'S', 'M', 'L', 'XL', 'XXL', 'XXXL']
  const rank = (option) => apparel.includes(option.value) ? apparel.indexOf(option.value) : apparel.length
  return sorted.sort((a, b) => rank(a) - rank(b))
})

// ERPNext matches attribute values case-insensitively, so "red" beside "Red" would add nothing new.
function canAdd(query) {
  const typed = query.trim()
  return Boolean(typed) && !options.value.some((option) => option.value.toLowerCase() === typed.toLowerCase())
}

function addTypedValue() {
  if (!canAdd(query.value)) return
  const typed = query.value.trim()
  addedValues.value.push(typed)
  selected.value = [...selected.value, typed]
  query.value = ''
  if (isColour.value && !defaultColour(typed)) editColour(typed, true)
}

const colourEditor = ref(null)
const colourPicker = ref(null)
const editing = ref(null)

async function editColour(value, justAdded = false) {
  editing.value = { value, justAdded, color: colors.value[value] ?? '' }
  await nextTick()
  colourPicker.value?.focus()
}

async function closeColourEditor() {
  const search = colourEditor.value?.closest('[data-slot="content-body"]')?.querySelector('[data-slot="input"]')
  editing.value = null
  await nextTick()
  search?.focus()
}

function keepColour() {
  const { value, color } = editing.value
  const { [value]: _previous, ...others } = colors.value
  colors.value = color ? { ...others, [value]: color } : others
  if (color && !selected.value.includes(value)) selected.value = [...selected.value, value]
}

function saveColour() {
  keepColour()
  closeColourEditor()
}

watch(open, (isOpen) => {
  if (isOpen || !editing.value) return
  keepColour()
  editing.value = null
})

const footer = ref(null)
function addOnEnter(event) {
  if (event.key !== 'Enter' || event.isComposing || editing.value || event.target.closest('button')) return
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
    :options="options"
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
    <template #prefix="{ selectedOptions }">
      <SwatchDot
        v-if="!isColour && selectedOptions.length === 1 && (selectedOptions[0].color || selectedOptions[0].image)"
        :color="selectedOptions[0].color"
        :image="selectedOptions[0].image"
        size="sm"
      />
    </template>
    <template #item-prefix="{ item }">
      <button
        v-if="item.canPickColour"
        type="button"
        class="inline-flex shrink-0 rounded-full hover:ring-2 hover:ring-outline-gray-3 focus-visible:focus-ring"
        :aria-label="__('{0} colour', [item.label])"
        @pointerdown.stop
        @pointerup.stop
        @keydown.enter.stop
        @keydown.space.stop
        @click.stop="editColour(item.value)"
      >
        <SwatchDot :color="item.color" size="sm" />
      </button>
      <SwatchDot v-else-if="isColour || item.color || item.image" :color="item.color" :image="item.image" size="sm" />
    </template>
    <!-- Replaces frappe-ui's Clear All / Select All row: a size list is picked, never bulk-selected. -->
    <template #footer="{ clear }">
      <div
        v-if="editing"
        ref="colourEditor"
        data-colour-editor
        class="space-y-3 p-3"
        role="group"
        :aria-label="__('{0} colour', [editing.value])"
        @keydown="$event.key !== 'Escape' && $event.stopPropagation()"
        @keydown.enter="$event.target.closest('button') || saveColour()"
      >
        <div class="flex items-center justify-between gap-3">
          <Button class="-ms-2" variant="ghost" icon-left="lucide-chevron-left rtl:-scale-x-100" :label="__('Back')" @click="closeColourEditor" />
          <span class="flex min-w-0 items-center gap-2 text-base-medium text-ink-gray-8">
            <SwatchDot :color="editing.color" size="sm" /><span class="truncate">{{ editing.value }}</span>
          </span>
        </div>
        <ColorPicker ref="colourPicker" v-model="editing.color" />
        <div class="flex justify-end gap-2">
          <Button v-if="editing.justAdded" variant="ghost" :label="__('Skip')" @click="closeColourEditor" />
          <Button variant="solid" :label="__('Done')" @click="saveColour" />
        </div>
      </div>
      <div v-else-if="canAdd(query) || selected.length" ref="footer" class="border-t border-outline-gray-1 p-1.5">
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

<style>
[data-slot='content-body']:has([data-colour-editor]) > :not([data-slot='footer']) {
  display: none;
}
</style>
