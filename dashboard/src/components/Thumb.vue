<script setup>
import { onMounted, ref, useTemplateRef, watch } from 'vue'

const props = defineProps({
  image: { type: String, default: null },
  size: { type: String, default: 'size-8' },
  alt: { type: String, default: '' },
  pulse: { type: Boolean, default: false },
})

const failed = ref(false)
const loaded = ref(false)
const picture = useTemplateRef('picture')
onMounted(() => (loaded.value = Boolean(picture.value?.complete)))
watch(
  () => props.image,
  () => {
    failed.value = false
    loaded.value = false
  },
)
</script>

<template>
  <img
    v-if="image && !failed"
    ref="picture"
    :src="image"
    class="shrink-0 rounded-4 bg-surface-gray-2 object-cover"
    :class="[size, { 'animate-pulse motion-reduce:animate-none': pulse && !loaded }]"
    :alt="alt"
    @load="loaded = true"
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
