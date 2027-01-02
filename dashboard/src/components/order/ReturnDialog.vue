<script setup>
import { computed, ref } from 'vue'
import { Button, Dialog, TextInput, toast } from 'frappe-ui'
import { useMethodAction, trySubmit } from '../../data/api'
import { __ } from '../../data/translation'

const props = defineProps({ order: { type: Object, required: true } })
const open = defineModel('open', { type: Boolean, required: true })
const emit = defineEmits(['created'])
const submit = useMethodAction('commera.api.admin.refunds.return_items')
const reason = ref('')
const lines = ref(Object.entries(props.order.returns.eligible).map(([code, available]) => {
  const item = props.order.items.find((line) => line.item_code === code)
  const title = [item?.title, item?.option, item?.size].filter(Boolean).join(' · ')
  return { code, title: title || code, available, qty: '0' }
}))
function lineError(line) {
  const value = Number(line.qty)
  if (!Number.isInteger(value) || value < 0 || value > line.available) {
    return __('Enter a whole number from 0 to {0}.', [line.available])
  }
  return ''
}

const hasAnyQty = computed(() => lines.value.some((line) => Number(line.qty) > 0))
const valid = computed(() => hasAnyQty.value && lines.value.every((line) => !lineError(line)))

async function create() {
  if (!valid.value || submit.loading) return
  const items = lines.value.filter((line) => Number(line.qty) > 0)
    .map((line) => ({ item_code: line.code, qty: Number(line.qty), reason: reason.value.trim() }))
  if (!(await trySubmit(submit, { sales_order_id: props.order.name, items }))) return
  toast.success(__('Return draft created'))
  emit('created')
  open.value = false
}
</script>

<template>
  <Dialog v-model:open="open" :title="__('Return items')" size="md" :dismissible="!submit.loading">
    <div class="space-y-4">
      <p class="text-p-sm text-ink-gray-6">
        {{ __('Review and submit the draft in ERPNext to restock. This step does not issue a refund.') }}
      </p>
      <div v-for="line in lines" :key="line.code" class="space-y-1">
        <label class="flex items-center justify-between gap-3">
          <span>{{ line.title }} <span class="text-sm text-ink-gray-5">{{ __('Up to {0}', [line.available]) }}</span></span>
          <TextInput v-model="line.qty" type="number" min="0" :max="line.available" class="w-20" :aria-label="line.title" />
        </label>
        <p v-if="lineError(line)" class="text-xs text-ink-red-7">{{ lineError(line) }}</p>
      </div>
      <TextInput v-model="reason" :label="__('Reason for return')" maxlength="140" />
    </div>
    <template #actions>
      <div class="flex flex-wrap items-center justify-end gap-2">
        <p v-if="!hasAnyQty" class="me-auto text-xs text-ink-gray-5">{{ __('Choose at least 1 item to return.') }}</p>
        <Button :label="__('Cancel')" :disabled="submit.loading" @click="open = false" />
        <Button variant="solid" :label="__('Create return draft')" :disabled="!valid" :loading="submit.loading" @click="create" />
      </div>
    </template>
  </Dialog>
</template>
