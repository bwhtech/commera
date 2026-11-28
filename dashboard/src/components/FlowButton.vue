<script setup>
import { Button } from 'frappe-ui'

// Frappe adds the launcher's script to the page only for users who may use Flow.
const hasFlow = Boolean(document.querySelector('script[src*="flow_launcher"]'))
</script>

<template>
  <!-- bottom-20 clears the phone shell's tab bar (about 3.7rem, more as an installed app); at bottom-5 it covered "More". -->
  <Button
    v-if="hasFlow"
    data-flow-toggle
    icon="lucide-sparkles"
    variant="solid"
    size="lg"
    class="fixed bottom-20 end-5 z-40 sm:bottom-5 rounded-full shadow-lg"
    :aria-label="__('Ask Flow')"
    :tooltip="__('Ask Flow')"
  />
</template>
