<script setup>
import StatusBadge from '../StatusBadge.vue'
import { isPlainPayment } from './orderView'

/**
 * An order's payment state, worded by describe_payment_state. Paid and cash on delivery are the normal
 * case, not something to act on, so they read as plain text in the inherited size rather than as badges.
 */
defineProps({ state: { type: Object, required: true } })
</script>

<template>
  <span v-if="isPlainPayment(state)" class="truncate text-ink-gray-6">{{ state.label }}</span>
  <StatusBadge v-else :status="state.key" :label="state.label" />
</template>
