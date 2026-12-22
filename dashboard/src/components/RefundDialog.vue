<script setup>
import { ref } from 'vue'
import { Button, Dialog, toast } from 'frappe-ui'
import { useMethodAction, trySubmit } from '../data/api'
import { moneyIn } from '../data/format'
import { __ } from '../data/translation'

const props = defineProps({
  orderId: { type: String, required: true },
  status: { type: Object, default: () => ({}) },
})

// Keep the reviewed receipt and amount fixed for this opening of the dialog.
const status = props.status
const money = (amount) => moneyIn(amount, status.currency, status.precision)

const open = defineModel('open', { type: Boolean, required: true })
const emit = defineEmits(['refresh'])

const refundAction = useMethodAction('commera.api.orders.create_refund_payment_entry')

// Block double clicks even before the request enters its loading state.
const refunding = ref(false)

async function refund() {
  if (refunding.value || !status.version) return
  refunding.value = true
  try {
    const refunded = await trySubmit(refundAction, {
      order_id: props.orderId,
      amount: status.refundable_amount,
      expected_version: status.version,
    })
    if (!refunded) {
      open.value = false
      emit('refresh')
      return
    }
    const paymentEntry = refundAction.data
    if (!paymentEntry) return

    open.value = false
    toast.success(__('Refund recorded for {0}', [money(status.refundable_amount)]), {
      description: __('Payment Entry {0} created.', [paymentEntry]),
    })
    emit('refresh')
  } finally {
    refunding.value = false
  }
}
</script>

<template>
  <Dialog v-model:open="open" :title="__('Refund this order')" size="sm" :dismissible="!refunding">
    <template #default>
      <div class="space-y-3">
        <p class="text-p-base text-ink-gray-7">
          {{
            status.manual
              ? __('Only record this after returning {0} to the customer for {1}. This action does not send money or change stock.', [money(status.refundable_amount), orderId])
              : __('{0} goes back to the customer on {1}, the same way they paid. This cannot be undone from here.', [money(status.refundable_amount), orderId])
          }}
        </p>

        <p v-if="status.amount_refunded" class="text-p-sm text-ink-gray-5">
          {{ __('{0} has already been refunded on this order.', [money(status.amount_refunded)]) }}
        </p>

        <p v-if="status.only_charges" class="text-p-sm text-ink-gray-5">
          {{ __('The goods are already fully refunded. Only shipping and other charges are left.') }}
        </p>
      </div>
    </template>

    <template #actions>
      <!-- Stacked on a phone, side by side from sm up; the money-moving button is
           never the one under a stray thumb at the top. -->
      <div class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button class="w-full sm:w-auto" :label="__('Keep the payment')" :disabled="refunding" @click="open = false" />
        <Button
          class="w-full sm:w-auto"
          variant="solid"
          theme="red"
          :label="status.manual ? __('Record refund') : __('Refund {0}', [money(status.refundable_amount)])"
          :loading="refunding"
          :disabled="refunding || !status.version"
          @click="refund"
        />
      </div>
    </template>
  </Dialog>
</template>
