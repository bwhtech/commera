<script setup>
import { computed, ref } from 'vue'
import Thumb from '../Thumb.vue'

const props = defineProps({
  name: { type: String, required: true },
  image: { type: String, default: null },
  screenshots: { type: Array, default: () => [] },
})

const selectedIndex = ref(0)
const selectedScreenshot = computed(() => props.screenshots[selectedIndex.value])
</script>

<template>
  <Thumb
    :image="selectedScreenshot?.image ?? image"
    :alt="selectedScreenshot ? `${name}: ${selectedScreenshot.label}` : name"
    size="aspect-video w-full"
    class="border border-outline-gray-2 object-top"
  />

  <ul v-if="screenshots.length > 1" class="mt-4 grid grid-cols-3 gap-3 sm:flex sm:flex-wrap">
    <li v-for="(screenshot, index) in screenshots" :key="screenshot.image" class="sm:w-40">
      <button
        type="button"
        class="group w-full touch-manipulation rounded-4 text-start transition-transform duration-150 ease-out-strong active:scale-[0.97] focus-visible:outline-none motion-reduce:transition-none motion-reduce:active:scale-100"
        :aria-pressed="index === selectedIndex"
        @click="selectedIndex = index"
      >
        <Thumb
          :image="screenshot.image"
          size="aspect-video w-full"
          class="border object-top group-focus-visible:ring-2 group-focus-visible:ring-outline-gray-5 group-focus-visible:ring-offset-2"
          :class="
            index === selectedIndex
              ? 'border-outline-gray-5 ring-1 ring-outline-gray-5'
              : 'border-outline-gray-2 can-hover:group-hover:border-outline-gray-4'
          "
        />
        <span
          class="mt-1.5 block truncate text-xs sm:text-sm"
          :class="index === selectedIndex ? 'text-ink-gray-9' : 'text-ink-gray-5'"
        >
          {{ screenshot.label }}
        </span>
      </button>
    </li>
  </ul>
</template>
