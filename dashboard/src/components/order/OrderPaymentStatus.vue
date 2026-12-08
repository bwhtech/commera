<script setup>
import StatusBadge from '../StatusBadge.vue'
import { isPlainPayment, plainPaymentInk } from './orderView'

/** An order's payment state, worded by describe_payment_state: plain text in the inherited size when
 *  there is nothing to act on, a badge otherwise. */
defineProps({ state: { type: Object, required: true } })
</script>

<template>
  <span v-if="isPlainPayment(state)" class="truncate" :class="plainPaymentInk(state)">{{ state.label }}</span>
  <StatusBadge v-else :status="state.key" :label="state.label" />
</template>
