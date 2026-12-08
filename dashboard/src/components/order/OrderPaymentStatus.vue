<script setup>
import StatusBadge from '../StatusBadge.vue'

/**
 * An order's payment state, worded by describe_payment_state. Cash on delivery is a way of paying, not
 * something to act on, so it reads as plain text in the inherited size rather than as a badge.
 */
defineProps({ state: { type: Object, required: true } })
</script>

<template>
  <span v-if="state.key === 'cod'" class="truncate text-ink-gray-6">{{ state.label }}</span>
  <StatusBadge v-else :status="state.key" :label="state.label" />
</template>
