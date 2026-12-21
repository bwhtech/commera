<script setup>
import { toast } from 'frappe-ui'
import EditableValue from '../EditableValue.vue'
import { useAdminAction } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { __ } from '../../data/translation'
import { stockCount, stockText, stockTone } from './stock'

const props = defineProps({
  size: { type: Object, required: true },
  title: { type: String, required: true },
  level: { type: Number, default: null },
  align: { type: String, default: 'end' },
  sentence: { type: Boolean, default: false },
})
const emit = defineEmits(['saved'])

const stockAction = useAdminAction('inventory.set_stock', { quiet: true })

async function submitStock(quantity) {
  if (quantity === null || quantity < 0) return __('Enter 0 or more.')
  try {
    await stockAction.submit({
      counts: [{ item_code: props.size.item_code, quantity, expected_quantity: props.size.stock ?? 0 }],
    })
  } catch (refusal) {
    emit('saved')
    return errorMessage(refusal)
  }
  toast.success(__('Stock updated'))
  emit('saved')
  return ''
}
</script>

<template>
  <EditableValue
    :model-value="size.stock ?? 0"
    :label="__('In stock')"
    :trigger-label="__('Edit stock of {0}', [title])"
    :submit="submitStock"
    :align="align"
  >
    <template #value>
      <span class="text-base" :class="stockTone(size.stock, level) || 'text-ink-gray-8'">
        {{ sentence ? stockText(size.stock, level) : stockCount(size.stock) }}
      </span>
    </template>
  </EditableValue>
</template>
