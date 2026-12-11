<script setup>
import DeliveryOptionsPanel from './DeliveryOptionsPanel.vue'

defineProps({
  active: { type: Boolean, default: false },
})

// Whether the option editor has taken over the tab; the carriers above hide on it.
const takeover = defineModel('configuring', { type: Boolean, default: false })
</script>

<template>
  <DeliveryOptionsPanel v-model:configuring="takeover" :active="active" />
</template>
