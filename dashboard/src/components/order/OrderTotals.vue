<script setup>
import { computed } from 'vue'
import { Tooltip } from 'frappe-ui'
import { discountMoney, money, shortDate } from '../../data/format'
import { erpnextLink } from '../../data/erpnext'
import { __ } from '../../data/translation'
import { paymentRows } from './orderView'

/** What the order adds up to, then where the money stands: paid and how, refunded, or still owed. */
const props = defineProps({ order: { type: Object, required: true } })

// Shown before its discount so the shipping row and the discount rows under it add up.
const shippingBeforeDiscount = computed(
  () => props.order.shipping + (props.order.shipping_discounts ?? []).reduce((sum, row) => sum + row.amount, 0),
)

const payments = computed(() => paymentRows(props.order))

const amountOf = (row) => (row.amount < 0 ? discountMoney(-row.amount) : money(row.amount))
</script>

<template>
  <div class="space-y-1.5 border-t border-outline-gray-1 px-4 py-3">
    <div class="flex justify-between gap-3 text-base text-ink-gray-7">
      <span>{{ __('Subtotal') }}</span><span class="tabular-nums">{{ money(order.total) }}</span>
    </div>
    <div
      v-for="(discount, index) in order.order_discounts"
      :key="`${index}-${discount.label}`"
      class="flex justify-between gap-3 text-base text-ink-gray-7"
    >
      <span class="min-w-0 truncate">
        {{ __('Discount') }}<span v-if="discount.label" class="text-ink-gray-6"> · {{ discount.label }}</span>
      </span>
      <span class="shrink-0 tabular-nums">{{ discountMoney(discount.amount) }}</span>
    </div>
    <div class="flex justify-between gap-3 text-base text-ink-gray-7">
      <!-- The service the shopper chose and paid for: an amount alone does not tell
           whoever packs this which delivery option to book. -->
      <span class="min-w-0 truncate">
        {{ __('Shipping') }}<span v-if="order.delivery_option" class="text-ink-gray-6"> · {{ order.delivery_option }}</span>
      </span>
      <span class="shrink-0 tabular-nums">{{ shippingBeforeDiscount ? money(shippingBeforeDiscount) : __('Free') }}</span>
    </div>
    <div
      v-for="(discount, index) in order.shipping_discounts"
      :key="`${index}-${discount.label}`"
      class="flex justify-between gap-3 text-base text-ink-gray-7"
    >
      <span class="min-w-0 truncate">
        {{ __('Shipping discount') }}<span class="text-ink-gray-6"> · {{ discount.label }}</span>
      </span>
      <span class="shrink-0 tabular-nums">{{ discountMoney(discount.amount) }}</span>
    </div>
    <div v-if="order.cod_charge" class="flex justify-between gap-3 text-base text-ink-gray-7">
      <span>{{ __('Cash on delivery charge') }}</span><span class="tabular-nums">{{ money(order.cod_charge) }}</span>
    </div>
    <div class="flex justify-between gap-3 text-base text-ink-gray-7">
      <span>{{ __('Tax') }}</span><span class="tabular-nums">{{ money(order.tax) }}</span>
    </div>
    <div v-for="fee in order.plugin_fees" :key="fee.description" class="flex justify-between gap-3 text-base text-ink-gray-7">
      <span>{{ fee.description }}</span><span class="tabular-nums">{{ money(fee.amount) }}</span>
    </div>
    <div class="flex justify-between gap-3 pt-1 text-base-semibold text-ink-gray-9">
      <span>{{ __('Total') }}</span><span class="tabular-nums">{{ money(order.grand_total) }}</span>
    </div>
  </div>

  <div v-if="payments.length" class="space-y-1.5 border-t border-outline-gray-1 px-4 py-3">
    <div
      v-for="row in payments"
      :key="row.key"
      class="flex justify-between gap-3"
      :class="row.strong ? 'text-base-semibold text-ink-gray-9' : 'text-base text-ink-gray-7'"
    >
      <span class="min-w-0 truncate">
        {{ row.label }}<span v-if="row.at" class="text-ink-gray-6 tabular-nums"> · </span>
        <Tooltip v-if="row.at && row.entry" :text="__('Open the refund in ERPNext')">
          <a
            :href="erpnextLink('Payment Entry', row.entry)"
            target="_blank"
            rel="noopener"
            class="inline-flex items-center gap-0.5 rounded text-ink-gray-6 tabular-nums underline decoration-outline-gray-3 underline-offset-2 hover:text-ink-gray-8 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
          >{{ shortDate(row.at) }}<span class="lucide-arrow-up-right size-3 shrink-0" aria-hidden="true" /></a>
        </Tooltip>
        <span v-else-if="row.at" class="text-ink-gray-6 tabular-nums">{{ shortDate(row.at) }}</span>
      </span>
      <span class="shrink-0 tabular-nums">{{ amountOf(row) }}</span>
    </div>
  </div>
</template>
