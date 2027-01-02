<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Dialog, TabButtons, TextInput } from 'frappe-ui'
import { moneyIn } from '../../data/format'
import { newRequestKey } from '../../data/api'
import { __ } from '../../data/translation'
import { firstNameOf } from '../customer/customerView'
import { collectionError, packageCodAmount, orderDueAmount } from './fulfilmentView'

/** Mark a COD package delivered and ask whether the money was collected. */
const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  order: { type: Object, required: true },
  pkg: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})
const money = (amount) => moneyIn(amount, props.order.currency)
const emit = defineEmits(['confirm'])

const isStorePickup = computed(() => Boolean(props.order.is_store_pickup))
const actionLabel = computed(() => (isStorePickup.value ? __('Mark as picked up') : __('Mark as delivered')))

const collected = ref('no')
const amount = ref('')
let requestKey = ''
const balance = computed(() => orderDueAmount(props.order))
const canCollect = computed(() => props.order.can_record_payment && balance.value > 0)
const error = computed(() => collected.value === 'no' ? '' : collectionError(amount.value, balance.value, money))
const options = computed(() => canCollect.value ? [
  { label: __('Yes, in cash'), value: 'cash' },
  { label: __('Yes, by UPI'), value: 'upi' },
  { label: __('Not yet'), value: 'no' },
] : [{ label: __('Not yet'), value: 'no' }])

const first = computed(() => firstNameOf(props.order.customer) || __('the customer'))
const cod = computed(() => packageCodAmount(props.order, props.pkg))
const due = computed(() => cod.value.amount)

watch(open, (isOpen) => {
  if (isOpen) {
    collected.value = canCollect.value ? 'cash' : 'no'
    amount.value = String(due.value)
    requestKey = newRequestKey()
  }
})

function submit() {
  if (!props.pkg || props.loading) return
  if (error.value) return
  emit('confirm', { deliveryNote: props.pkg.id, collected: collected.value, amount: Number(amount.value), requestKey })
}
</script>

<template>
  <Dialog v-model:open="open" :title="actionLabel" size="md">
    <div class="space-y-3">
      <p v-if="!isStorePickup || pkg?.tracking" class="-mt-3 text-p-sm text-ink-gray-6">
        {{
          pkg?.tracking
            ? `${pkg.tracking.courier} ${pkg.tracking.number}`
            : __('No tracking on this package')
        }}
      </p>
      <template v-if="canCollect">
        <p class="text-base text-ink-gray-8">
          {{
            isStorePickup
              ? __('Did {0} pay {1} at pickup?', [first, money(due)])
              : __('Did {0} pay {1} on delivery?', [first, money(due)])
          }}
        </p>
        <p v-if="cod.split" class="text-p-sm text-ink-gray-6">{{
          isStorePickup ? __('Suggested amount for this package') : __('Split COD order · suggested amount for this package')
        }}</p>
        <TabButtons v-model="collected" :options="options" />
        <template v-if="collected !== 'no'">
          <TextInput
            v-model="amount"
            type="number"
            :label="__('Amount collected')"
            :aria-invalid="Boolean(error)"
            aria-describedby="collection-hint"
            :disabled="loading"
          />
          <Button v-if="cod.split" :label="__('Use full order balance')" @click="amount = String(orderDueAmount(order))" />
        </template>
        <p id="collection-hint" class="text-p-sm tabular-nums" aria-live="polite" :class="error ? 'text-ink-red-4' : 'text-ink-gray-7'">
          <template v-if="error">{{ error }}</template>
          <template v-else-if="collected === 'no'">{{ __('It stays due. Record it later on the payment card.') }}</template>
          <template v-else-if="balance - Number(amount) <= 0">{{ __('Records {0} · Paid in full', [money(Number(amount))]) }}</template>
          <template v-else>{{ __('Records {0} · {1} left due', [money(Number(amount)), money(balance - Number(amount))]) }}</template>
        </p>
      </template>
      <p v-else-if="balance > 0" class="text-base text-ink-gray-8">
        {{
          isStorePickup
            ? __('{0} is still due. Someone with payment access can record it after pickup.', [money(balance)])
            : __('{0} is still due on delivery. You do not have permission to record payments — someone with payment access can record it after delivery.', [money(balance)])
        }}
      </p>
      <p v-else class="text-p-sm text-ink-gray-7">
        {{ __('Paid in full') }}
      </p>
    </div>
    <template #actions>
      <div class="flex justify-end gap-2">
        <Button variant="ghost" :label="__('Cancel')" @click="open = false" />
        <Button
          variant="solid"
          theme="gray"
          icon-left="lucide-circle-check"
          :label="actionLabel"
          :loading="loading"
          :disabled="Boolean(error)"
          @click="submit"
        />
      </div>
    </template>
  </Dialog>
</template>
