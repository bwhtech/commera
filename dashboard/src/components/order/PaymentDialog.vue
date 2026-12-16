<script setup>
import { moneyIn } from '../../data/formatter'
import { computed, reactive, watch } from 'vue'
import { Button, Dialog, Select, TextInput } from 'frappe-ui'
import { symbolFor } from '../../data/format'
import { newRequestKey } from '../../data/api'
import { __ } from '../../data/translation'
import { PAYMENT_METHODS, orderDueAmount } from './fulfilmentView'

/** Record money received outside checkout (COD, UPI, bank transfer, courier remittance). */
const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  order: { type: Object, required: true },
  loading: { type: Boolean, default: false },
})
const money = (amount) => moneyIn(amount, props.order.currency)
const emit = defineEmits(['save'])

const methods = PAYMENT_METHODS.map((method) => ({ label: __(method), value: method }))
const due = computed(() => orderDueAmount(props.order))
const currencySymbol = computed(() => symbolFor(props.order.currency))
const form = reactive({ amount: '', method: 'Cash' })
let requestKey = ''

watch(open, (isOpen) => {
  if (!isOpen) return
  Object.assign(form, { amount: String(due.value), method: 'Cash' })
  requestKey = newRequestKey()
})

function submit() {
  const value = Number(form.amount)
  if (!(value > 0) || props.loading) return
  emit('save', { amount: value, method: form.method, requestKey })
}
</script>

<template>
  <Dialog v-model:open="open" :title="__('Record payment')" size="sm">
    <div class="space-y-4">
      <p class="-mt-3 text-p-sm text-ink-gray-6">
        {{ __('{0} due of {1}', [money(due), money(order.grand_total)]) }}
      </p>
      <TextInput v-model="form.amount" type="number" :label="__('Amount')">
        <template #prefix>
          <span class="text-base text-ink-gray-5">{{ currencySymbol }}</span>
        </template>
      </TextInput>
      <Select v-model="form.method" :label="__('Method')" :options="methods" />
    </div>
    <template #actions>
      <div class="flex justify-end gap-2">
        <Button variant="ghost" :label="__('Cancel')" @click="open = false" />
        <Button
          variant="solid"
          theme="gray"
          :label="__('Record payment')"
          :loading="loading"
          :disabled="!(Number(form.amount) > 0)"
          @click="submit"
        />
      </div>
    </template>
  </Dialog>
</template>
