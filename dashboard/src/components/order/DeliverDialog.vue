<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Dialog, TabButtons, TextInput } from 'frappe-ui'
import { moneyIn } from '../../data/formatter'
import { newRequestKey } from '../../data/api'
import { __ } from '../../data/translation'
import { firstNameOf } from '../customer/customerView'
import { packageCodAmount, orderDueAmount } from './fulfilmentView'

/** Mark a COD package delivered and ask whether the money was collected. */
const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  order: { type: Object, required: true },
  pkg: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})
const money = (amount) => moneyIn(amount, props.order.currency)
const emit = defineEmits(['confirm'])

const collected = ref('no')
const amount = ref('')
let requestKey = ''
const options = computed(() => props.order.can_record_payment ? [
  { label: __('Yes, in cash'), value: 'cash' },
  { label: __('Yes, by UPI'), value: 'upi' },
  { label: __('Not yet'), value: 'no' },
] : [{ label: __('Not yet'), value: 'no' }])

const first = computed(() => firstNameOf(props.order.customer) || __('the customer'))
const cod = computed(() => packageCodAmount(props.order, props.pkg))
const due = computed(() => cod.value.amount)

watch(open, (isOpen) => {
  if (isOpen) {
    collected.value = props.order.can_record_payment ? 'cash' : 'no'
    amount.value = String(due.value)
    requestKey = newRequestKey()
  }
})

function submit() {
  if (!props.pkg || props.loading) return
  if (collected.value !== 'no' && (!(Number(amount.value) > 0) || Number(amount.value) > orderDueAmount(props.order))) return
  emit('confirm', { deliveryNote: props.pkg.id, collected: collected.value, amount: Number(amount.value), requestKey })
}
</script>

<template>
  <Dialog v-model:open="open" :title="__('Mark as delivered')" size="md">
    <div class="space-y-3">
      <p class="-mt-3 text-p-sm text-ink-gray-6">
        {{
          pkg?.tracking
            ? `${pkg.tracking.courier} ${pkg.tracking.number}`
            : __('No tracking on this package')
        }}
      </p>
      <p class="text-base text-ink-gray-8">
        {{ __('Did {0} pay the {1} cash on delivery?', [first, money(due)]) }}
      </p>
      <p v-if="cod.split" class="text-p-sm text-ink-gray-6">{{ __('Split COD order · suggested amount for this package') }}</p>
      <TabButtons v-model="collected" :options="options" />
      <template v-if="collected !== 'no'">
        <TextInput v-model="amount" type="number" :label="__('Amount collected')" />
        <Button v-if="cod.split" :label="__('Collect full order balance')" @click="amount = String(orderDueAmount(order))" />
      </template>
      <p class="text-p-sm text-ink-gray-5">
        {{
          collected === 'no'
            ? __('It stays due. Record it later on the payment card.')
            : __('Records {0} received today.', [money(Number(amount))])
        }}
      </p>
    </div>
    <template #actions>
      <div class="flex justify-end gap-2">
        <Button variant="ghost" :label="__('Cancel')" @click="open = false" />
        <Button
          variant="solid"
          theme="gray"
          icon-left="lucide-circle-check"
          :label="__('Mark as delivered')"
          :loading="loading"
          @click="submit"
        />
      </div>
    </template>
  </Dialog>
</template>
