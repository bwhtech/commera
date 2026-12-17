<script setup>
import { computed } from 'vue'
import { Button } from 'frappe-ui'
import OrderPaymentStatus from './OrderPaymentStatus.vue'
import OrderTotals from './OrderTotals.vue'
import { shownPaymentMethod } from './orderView'
import { erpnextLink } from '../../data/erpnext'
import { money } from '../../data/format'
import { __ } from '../../data/translation'

/** Where the money stands: the state and method, the total, how it adds up, and the invoice. */
const props = defineProps({
  order: { type: Object, required: true },
  canRefund: { type: Boolean, default: false },
})
defineEmits(['print-invoice', 'refund'])

const method = computed(() => shownPaymentMethod(props.order))
const isCancelled = computed(() => props.order.state.key === 'cancelled')
const hasInvoice = computed(() => Boolean(props.order.invoices?.length))
</script>

<template>
  <section class="rounded-5 border border-outline-gray-1">
    <div class="px-4 pt-4">
      <div class="flex items-center justify-between gap-3 text-sm text-ink-gray-6">
        <span class="shrink-0">{{ __('Payment') }}</span>
        <span class="flex min-w-0 items-center gap-1">
          <OrderPaymentStatus :state="order.payment_state" />
          <span v-if="method" class="truncate">· {{ method }}</span>
        </span>
      </div>
      <p
        class="mt-1 text-2xl-semibold tabular-nums"
        :class="isCancelled ? 'text-ink-gray-5 line-through' : 'text-ink-gray-9'"
      >
        {{ money(order.payable_total ?? order.grand_total) }}
      </p>
    </div>

    <div class="mt-3">
      <OrderTotals :order="order" />
    </div>

    <div v-if="hasInvoice || canRefund" class="border-t border-outline-gray-1 px-4 py-3">
      <a
        v-for="invoice in order.invoices"
        :key="invoice"
        :href="erpnextLink('Sales Invoice', invoice)"
        target="_blank"
        rel="noopener"
        class="flex w-fit max-w-full items-center gap-1 rounded text-sm text-ink-gray-6 tabular-nums hover:text-ink-gray-8 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
      >
        <span class="truncate">{{ __('Invoice {0}', [invoice]) }}</span>
        <span class="lucide-arrow-up-right size-3 shrink-0" aria-hidden="true" />
      </a>
      <div class="flex flex-wrap gap-2" :class="{ 'mt-2.5': hasInvoice }">
        <Button
          v-if="hasInvoice"
          variant="outline"
          size="sm"
          icon-left="lucide-printer"
          :label="__('Print invoice')"
          @click="$emit('print-invoice')"
        />
        <Button v-if="canRefund" variant="outline" size="sm" icon-left="lucide-rotate-ccw" :label="__('Refund')" @click="$emit('refund')" />
      </div>
    </div>
  </section>
</template>
