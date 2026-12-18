<script setup>
import { computed, nextTick, ref } from 'vue'
import { Button, FormControl, Popover, toast } from 'frappe-ui'
import { useAdminAction } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { __ } from '../../data/translation'
import { stockCount, stockTone } from './stock'

const props = defineProps({
  sizes: { type: Array, required: true },
  title: { type: String, required: true },
})
const emit = defineEmits(['saved'])

const stockAction = useAdminAction('inventory.set_stock', { quiet: true })
const drafts = ref({})
const error = ref('')
const fields = ref(null)

const total = computed(() => props.sizes.reduce((sum, size) => sum + (size.stock ?? 0), 0))
const draftTotal = computed(() => props.sizes.reduce((sum, size) => sum + (Number(drafts.value[size.item_code]) || 0), 0))

function reset() {
  drafts.value = Object.fromEntries(props.sizes.map((size) => [size.item_code, size.stock ?? 0]))
  error.value = ''
}

async function save(close) {
  if (stockAction.loading) return
  const counts = props.sizes.map((size) => ({ size, draft: drafts.value[size.item_code] }))
  if (counts.some(({ draft }) => draft === '' || draft == null || Number(draft) < 0)) {
    error.value = __('Enter 0 or more.')
    return
  }
  const changed = counts.filter(({ size, draft }) => Number(draft) !== (size.stock ?? 0))
  if (!changed.length) return close()
  try {
    await stockAction.submit({
      counts: changed.map(({ size, draft }) => ({
        item_code: size.item_code,
        quantity: Number(draft),
        expected_quantity: size.stock ?? 0,
      })),
    })
  } catch (refusal) {
    error.value = errorMessage(refusal)
    emit('saved')
    await nextTick()
    fields.value?.querySelector('input')?.focus()
    return
  }
  toast.success(__('Stock updated'))
  emit('saved')
  close()
}

function cancel(close) {
  reset()
  close()
}
</script>

<template>
  <Popover align="end" :offset="4" @open="reset">
    <template #trigger="{ open }">
      <button
        class="group flex flex-row-reverse items-center gap-1 rounded-4 px-1.5 py-0.5 tabular-nums"
        :class="open ? 'bg-surface-gray-3 text-ink-gray-8' : 'text-ink-gray-7 hover:bg-surface-gray-2'"
        :aria-label="__('Edit stock of {0}', [title])"
        @click.stop.prevent
      >
        <span class="text-base" :class="total > 0 ? 'text-ink-gray-8' : stockTone(0)">{{ stockCount(total) }}</span>
        <span
          class="lucide-pencil size-3 text-ink-gray-6 transition-opacity"
          :class="open ? 'opacity-100' : 'opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100'"
          aria-hidden="true"
        />
      </button>
    </template>

    <template #default="{ close }">
      <div ref="fields" class="w-60 space-y-3 p-3">
        <p class="text-sm text-ink-gray-6">{{ __('{0} · In stock', [title]) }}</p>
        <div class="max-h-72 space-y-2 overflow-y-auto">
          <div v-for="size in sizes" :key="size.item_code" class="flex items-center justify-between gap-3">
            <span class="min-w-0 truncate text-base text-ink-gray-8">{{ size.size }}</span>
            <FormControl
              v-model="drafts[size.item_code]"
              class="w-24 shrink-0"
              type="number"
              inputmode="decimal"
              placeholder="0"
              :aria-label="__('In stock of {0}', [size.size])"
              @keyup.enter="save(close)"
            />
          </div>
        </div>
        <p v-if="error" class="text-sm text-ink-red-7" role="alert">{{ error }}</p>
        <div class="flex items-center justify-end gap-2">
          <span class="me-auto text-sm text-ink-gray-6 tabular-nums">{{ __('Total {0}', [draftTotal]) }}</span>
          <Button :label="__('Cancel')" :disabled="stockAction.loading" @click="cancel(close)" />
          <Button :label="__('Save')" variant="solid" theme="gray" :loading="stockAction.loading" @click="save(close)" />
        </div>
      </div>
    </template>
  </Popover>
</template>
