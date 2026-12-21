<script setup>
import { ref, watch } from 'vue'
import { Skeleton } from 'frappe-ui'

const props = defineProps({
  live: { type: Boolean, default: false },
  url: { type: String, required: true },
  host: { type: String, required: true },
  image: { type: String, default: null },
})

const loaded = ref(false)
const failed = ref(false)
watch(
  () => props.image,
  () => {
    loaded.value = false
    failed.value = false
  },
)
</script>

<template>
  <div class="relative w-full pb-3 sm:w-[22rem]">
    <a
      :href="url"
      target="_blank"
      rel="noopener"
      class="group relative block"
      :aria-label="live ? __('View your storefront') : __('Preview your storefront')"
    >
      <div
        class="relative overflow-hidden rounded-5 border border-outline-gray-2 bg-surface-base shadow-md transition-transform duration-200 ease-out-strong group-hover:-translate-y-0.5 group-active:scale-[0.99] motion-reduce:transition-none"
      >
        <div class="flex items-center gap-1 border-b border-outline-gray-1 bg-surface-gray-1 px-2.5 py-1.5">
          <span v-for="dot in 3" :key="dot" class="size-1.5 rounded-full bg-surface-gray-4" />
          <div class="mx-auto flex min-w-0 items-center gap-1 rounded-full bg-surface-base px-2.5 py-0.5 text-2xs text-ink-gray-5">
            <span class="size-2.5 shrink-0" :class="live ? 'lucide-globe' : 'lucide-lock'" aria-hidden="true" />
            <span class="truncate">{{ host }}</span>
          </div>
          <span class="w-6" />
        </div>

        <div class="relative aspect-video overflow-hidden bg-surface-gray-2">
          <div class="absolute inset-0 flex flex-col gap-2.5 p-3" aria-hidden="true">
            <div class="flex items-center justify-between">
              <Skeleton class="h-2.5 w-16 rounded-full" />
              <Skeleton class="h-2.5 w-10 rounded-full" />
            </div>
            <Skeleton class="h-20 w-full rounded-3 sm:h-24" />
            <div class="grid flex-1 grid-cols-4 gap-2">
              <Skeleton v-for="tile in 4" :key="tile" class="h-full rounded-3" />
            </div>
          </div>
          <img
            v-if="image && !failed"
            :src="image"
            alt=""
            decoding="async"
            class="absolute inset-0 size-full object-cover object-top transition-[opacity,filter] duration-300 ease-out-strong motion-reduce:transition-none"
            :class="loaded ? (live ? 'opacity-90' : 'opacity-60 saturate-[0.75] dark:opacity-50') : 'opacity-0'"
            @load="loaded = true"
            @error="failed = true"
          />

          <!-- Dimmed foreground scrim keeps the quiet status pill readable on any theme in light and dark mode. -->
          <div
            class="absolute inset-0 flex items-center justify-center transition-[background-color,backdrop-filter] duration-200"
            :class="live ? 'bg-black-overlay-100' : 'bg-black-overlay-200 backdrop-blur-[1px] dark:bg-black-overlay-400'"
          >
            <div
              class="inline-flex items-center rounded-full border border-outline-alpha-gray-3 bg-surface-base/80 px-2.5 py-1 text-xs-medium text-ink-gray-8 shadow-sm backdrop-blur-md"
            >
              <Transition
                mode="out-in"
                enter-active-class="transition-[opacity,transform] duration-200 ease-out-strong"
                enter-from-class="scale-95 opacity-0 motion-reduce:scale-100"
                leave-active-class="transition-opacity duration-100 ease-out-strong"
                leave-to-class="opacity-0"
              >
                <span :key="live ? 'live' : 'private'" class="flex items-center gap-1.5">
                  <span v-if="live" class="size-2 rounded-full bg-surface-green-7" />
                  <span v-else class="lucide-lock size-3 text-ink-gray-6" aria-hidden="true" />
                  {{ live ? __('Live') : __('Private') }}
                </span>
              </Transition>
            </div>
          </div>
        </div>
      </div>

      <span class="pointer-events-none absolute inset-x-0 -bottom-3 flex justify-center">
        <span
          class="inline-flex items-center gap-1 rounded-full border border-outline-gray-2 bg-surface-base px-3 py-1 text-xs-medium text-ink-gray-8 shadow-md transition-colors duration-150 group-hover:bg-surface-gray-1"
        >
          {{ live ? __('View store') : __('Preview store') }}
          <span class="lucide-arrow-up-right size-3 text-ink-gray-6" aria-hidden="true" />
        </span>
      </span>
    </a>
  </div>
</template>
