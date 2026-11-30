<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Button, ErrorMessage, TextInput } from 'frappe-ui'
import DialogShell from './DialogShell.vue'
import SwatchPicker from './SwatchPicker.vue'
import { useAdminAction, trySubmit } from '../data/api'
import { __ } from '../data/translation'

const props = defineProps({
  attribute: { type: Object, default: null },
})

const open = defineModel('open', { type: Boolean, default: false })
const emit = defineEmits(['saved'])

const setAction = useAdminAction('catalog.set_swatch')
const clearAction = useAdminAction('catalog.clear_swatch')
const renameAction = useAdminAction('catalog.rename_attribute_value')
const addAction = useAdminAction('catalog.add_attribute_value')

const rows = ref([])
const nameInputs = ref({})
const savingValue = ref('')
const editingValue = ref('')
const cancelling = ref(false)
const newValue = ref('')

const isColour = computed(() => Boolean(props.attribute?.is_colour))

watch(
  () => props.attribute,
  (attribute) => {
    rows.value = (attribute?.values ?? []).map((entry) => ({ ...entry }))
    editingValue.value = ''
    newValue.value = ''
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
  rows.value.push({ value, color: null, image: null, used_by: 0 })
  newValue.value = ''
  emit('saved')
}
</script>

<template>
  <DialogShell
    v-model:open="open"
    size="2xl"
    :title="attribute ? attribute.name : __('Attribute')"
    close-button="always"
  >
    <template v-if="attribute" #header>
      <p class="mt-1 text-p-sm text-ink-gray-5">
        <template v-if="isColour">
          {{ __('A shopper sees these instead of the words. Upload an image for a pattern a flat colour cannot show, such as denim, floral or marble.') }}
        </template>
        <template v-else>
          {{ __('The choices a shopper picks from. Click a name to rename one.') }}
        </template>
      </p>
      <div class="mt-4 flex items-end gap-2 text-start">
        <TextInput
          v-model="newValue"
          class="min-w-0 flex-1"
          :label="__('Add a value to {0}', [attribute.name])"
          :placeholder="__('Type a new one')"
          @keydown.enter="addValue"
        />
        <Button :label="__('Add')" :loading="addAction.loading" @click="addValue" />
      </div>
      <ErrorMessage class="mt-2 text-start" :message="addAction.error?.message" />
    </template>

    <div v-if="attribute && rows.length" class="divide-y divide-outline-gray-1 border-y border-outline-gray-1">
      <div v-for="row in rows" :key="row.value" class="flex items-center gap-3 py-3">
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
        <button
          v-else
          type="button"
          class="group flex min-w-0 flex-1 items-center gap-1.5 rounded-4 px-2 py-1 text-start text-base"
          :class="
            row.used_by
              ? 'cursor-not-allowed text-ink-gray-5'
              : 'text-ink-gray-8 hover:bg-surface-gray-3'
          "
          :title="
            row.used_by
              ? row.used_by === 1
                ? __('Used by 1 product. Renaming would leave its SKUs and links saying {0}.', [row.value])
                : __('Used by {0} products. Renaming would leave their SKUs and links saying {1}.', [row.used_by, row.value])
              : __('Rename {0}', [row.value])
          "
          @click="startRename(row)"
        >
          <span class="min-w-0 flex-1 truncate">{{ row.value }}</span>
          <span
            class="size-3.5 shrink-0 opacity-0 transition-opacity group-hover:opacity-100"
            :class="row.used_by ? 'lucide-lock' : 'lucide-pencil'"
            aria-hidden="true"
          />
        </button>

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
