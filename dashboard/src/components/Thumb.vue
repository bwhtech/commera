<script setup>
import { ref, watch } from 'vue'

const props = defineProps({
  image: { type: String, default: null },
  size: { type: String, default: 'size-8' },
  alt: { type: String, default: '' },
})

const failed = ref(false)
watch(() => props.image, () => (failed.value = false))
</script>

<template>
  <img
    v-if="image && !failed"
    :src="image"
    class="shrink-0 rounded-4 bg-surface-gray-2 object-cover"
    :class="size"
    :alt="alt"
    @error="failed = true"
  />
  <div
    v-else
    class="grid shrink-0 place-content-center rounded-4 bg-surface-gray-2 text-ink-gray-4"
    :class="size"
    aria-hidden="true"
  >
    <span class="lucide-image size-4" />
  </div>
</template>
