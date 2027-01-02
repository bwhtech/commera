<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Button, ErrorMessage, TextInput, Tooltip } from 'frappe-ui'
import DialogShell from './DialogShell.vue'
import SwatchPicker from './SwatchPicker.vue'
import { useAdminAction, trySubmit } from '../data/api'
import { errorMessage } from '../data/errors'
import { __ } from '../data/translation'

const props = defineProps({
  attribute: { type: Object, default: null },
})

const open = defineModel('open', { type: Boolean, default: false })
const emit = defineEmits(['saved'])

const setAction = useAdminAction('catalog.set_swatch')
const clearAction = useAdminAction('catalog.clear_swatch')
const renameAction = useAdminAction('catalog.rename_attribute_value')
const addAction = useAdminAction('catalog.add_attribute_value', { quiet: true })

const rows = ref([])
const nameInputs = ref({})
const savingValue = ref('')
const editingValue = ref('')
const cancelling = ref(false)
const newValue = ref('')
const newSwatch = ref({ color: '', image: '' })
const rowElements = ref({})
const addedValue = ref('')

const isColour = computed(() => Boolean(props.attribute?.is_colour))

watch(
  () => props.attribute,
  (attribute) => {
    rows.value = (attribute?.values ?? []).map((entry) => ({ ...entry }))
    editingValue.value = ''
    newValue.value = ''
    newSwatch.value = { color: '', image: '' }
  },
  { immediate: true },
)

async function startRename(row) {
  if (row.used_by) return
  editingValue.value = row.value
  await nextTick()
  const input = nameInputs.value[row.value]
  input?.focus?.()
  input?.select?.()
}

// Escape leaves through the same blur as Enter, so it has to say it meant to discard.
function cancelRename(event) {
  cancelling.value = true
  event.target.blur()
}

async function commitRename(row, typed) {
  editingValue.value = ''
  if (cancelling.value) {
    cancelling.value = false
    return
  }

  const next = (typed ?? '').trim()
  if (!next || next === row.value) return

  savingValue.value = row.value
  const renamed = await trySubmit(renameAction, {
    attribute: props.attribute.name,
    value: row.value,
    new_value: next,
  })
  savingValue.value = ''
  if (!renamed) return
  row.value = next
  emit('saved')
}

async function save(row, changes) {
  const next = { ...row, ...changes }
  if (!next.color && !next.image) return clear(row)

  savingValue.value = row.value
  const saved = await trySubmit(setAction, {
    attribute: props.attribute.name,
    value: row.value,
    color: next.color ?? '',
    image: next.image ?? '',
  })
  savingValue.value = ''
  if (!saved) return
  Object.assign(row, changes)
  emit('saved')
}

async function clear(row) {
  savingValue.value = row.value
  const cleared = await trySubmit(clearAction, { attribute: props.attribute.name, value: row.value })
  savingValue.value = ''
  if (!cleared) return
  row.color = null
  row.image = null
  emit('saved')
}

async function addValue() {
  const value = newValue.value.trim()
  if (!value) return
  const added = await trySubmit(addAction, { attribute: props.attribute.name, value })
  if (!added) return

  rows.value.push(addAction.data.values.find((entry) => entry.value === value))
  newValue.value = ''
  const { color, image } = newSwatch.value
  newSwatch.value = { color: '', image: '' }
  if (color || image) await save(rows.value.at(-1), { color, image })
  else emit('saved')

  addedValue.value = value
  await nextTick()
  rowElements.value[value]?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  setTimeout(() => {
    if (addedValue.value === value) addedValue.value = ''
  }, 1500)
}

function usageMessage(row) {
  const [first, second] = row.used_in ?? []
  const more = row.used_by - (row.used_in?.length ?? 0)
  if (!first) {
    return row.used_by === 1
      ? __('Used by 1 product, so it can’t be renamed.')
      : __('Used by {0} products, so it can’t be renamed.', [row.used_by])
  }
  if (!second) return __('Used by {0}, so it can’t be renamed.', [first])
  if (more > 0) return __('Used by {0}, {1}, and {2} more, so it can’t be renamed.', [first, second, more])
  return __('Used by {0} and {1}, so it can’t be renamed.', [first, second])
}
</script>

<template>
  <DialogShell
    v-model:open="open"
    size="2xl"
    :title="attribute ? attribute.name : __('Option')"
    close-button="always"
  >
    <template v-if="attribute" #header>
      <p v-if="!isColour" class="mt-1 text-p-sm text-ink-gray-5">
        {{ __('The choices a shopper picks from. Click a name to rename one.') }}
      </p>
      <div class="mt-4 flex items-end gap-2 text-start">
        <TextInput
          v-model="newValue"
          class="min-w-0 flex-1"
          :label="__('Add a value to {0}', [attribute.name])"
          :placeholder="__('Type a new one')"
          @keydown.enter="addValue"
        />
        <SwatchPicker
          v-if="isColour"
          class="mb-0.5"
          :color="newSwatch.color"
          :image="newSwatch.image"
          :label="newValue.trim() || __('New value')"
          @save="Object.assign(newSwatch, $event)"
          @clear="newSwatch = { color: '', image: '' }"
        />
        <Button :label="__('Add')" :loading="addAction.loading" @click="addValue" />
      </div>
      <ErrorMessage class="mt-2 text-start" :message="addAction.error ? errorMessage(addAction.error) : ''" />
    </template>

    <div v-if="attribute && rows.length" class="divide-y divide-outline-gray-1">
      <div
        v-for="row in rows"
        :key="row.value"
        :ref="(element) => (rowElements[row.value] = element)"
        class="flex scroll-my-3 items-center gap-3 rounded-4 py-3 transition-colors duration-700"
        :class="{ 'bg-surface-gray-2': addedValue === row.value }"
      >
        <input
          v-if="editingValue === row.value"
          :ref="(element) => (nameInputs[row.value] = element)"
          :value="row.value"
          class="min-w-0 flex-1 rounded-4 border border-transparent bg-surface-gray-2 px-2 py-1 text-base text-ink-gray-8 hover:bg-surface-gray-3 focus:border-outline-gray-4 focus:bg-surface-base focus:shadow-sm focus:ring-0 focus-visible:outline-none"
          :aria-label="__('Rename {0}', [row.value])"
          @keyup.enter="$event.target.blur()"
          @keyup.escape="cancelRename"
          @blur="commitRename(row, $event.target.value)"
        />
        <Tooltip v-else :text="row.used_by ? usageMessage(row) : __('Rename {0}', [row.value])">
          <button
            type="button"
            class="group flex min-w-0 flex-1 items-center gap-1.5 rounded-4 px-2 py-1 text-start text-base"
            :class="
              row.used_by
                ? 'cursor-not-allowed text-ink-gray-5'
                : 'text-ink-gray-8 hover:bg-surface-gray-3'
            "
            :aria-label="row.used_by ? usageMessage(row) : __('Rename {0}', [row.value])"
            @click="startRename(row)"
          >
            <span class="min-w-0 flex-1 truncate">{{ row.value }}</span>
            <span
              class="size-3.5 shrink-0 opacity-0 transition-opacity group-hover:opacity-100"
              :class="row.used_by ? 'lucide-lock' : 'lucide-pencil'"
              aria-hidden="true"
            />
          </button>
        </Tooltip>

        <SwatchPicker
          v-if="isColour"
          :color="row.color"
          :image="row.image"
          :label="row.value"
          :saving="savingValue === row.value"
          @save="save(row, $event)"
          @clear="clear(row)"
        />
      </div>
    </div>
  </DialogShell>
</template>
