<script setup>
import { Button } from 'frappe-ui'

// Frappe adds the launcher's script to the page only for users who may use Flow.
const hasFlow = Boolean(document.querySelector('script[src*="flow_launcher"]'))
</script>

<template>
  <Button
    v-if="hasFlow"
    data-flow-toggle
    icon="lucide-sparkles"
    variant="solid"
    size="lg"
    class="fixed bottom-5 end-5 z-40 rounded-full shadow-lg"
    :aria-label="__('Ask Flow')"
    :tooltip="__('Ask Flow')"
  />
</template>
