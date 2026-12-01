<script setup>
/** The photo spot of a product page before it has photos: a line icon of the product, on its swatch. */
import { computed } from 'vue'
import { productIcon } from '../data/productIcons'

const props = defineProps({
  title: { type: String, default: '' },
  collection: { type: String, default: '' },
  color: { type: String, default: '' },
  image: { type: String, default: '' },
  label: { type: String, default: '' },
})

const icon = computed(() => productIcon(props.title, props.collection))

// The colour itself is data, not styling, so it cannot come from a Tailwind class.
const fill = computed(() => {
  if (props.image) return { backgroundImage: `url(${props.image})`, backgroundSize: 'cover' }
  if (props.color) return { backgroundColor: props.color }
  return {}
})

const hasSwatch = computed(() => Boolean(props.image || props.color))

const iconClass = computed(() => {
  if (!props.color || props.image) return 'text-ink-gray-3'
  const hex = props.color.replace('#', '')
  const full = hex.length === 3 ? [...hex].map((digit) => digit + digit).join('') : hex
  const [red, green, blue] = [0, 2, 4].map((start) => parseInt(full.slice(start, start + 2), 16))
  if ([red, green, blue].some(Number.isNaN)) return 'text-ink-gray-3'
  const isDark = 0.299 * red + 0.587 * green + 0.114 * blue < 150
  // Swatch data does not flip with the theme, so its contrasting ink must keep the same lightness.
  return isDark ? 'text-ink-base dark:text-ink-gray-9' : 'text-ink-gray-9 dark:text-ink-base'
})
</script>

<template>
  <div
    class="relative grid aspect-square place-items-center overflow-hidden rounded-4 transition-[background-color] duration-300 ease-out"
    :class="hasSwatch ? '' : 'bg-surface-gray-2'"
    :style="fill"
  >
    <Transition
      enter-active-class="transition-[opacity,transform,filter] duration-500 ease-[cubic-bezier(0.34,1.4,0.64,1)] motion-reduce:transition-opacity motion-reduce:duration-200"
      enter-from-class="opacity-0 scale-50 -rotate-12 blur-[3px] motion-reduce:scale-100 motion-reduce:rotate-0 motion-reduce:blur-0"
      leave-active-class="absolute transition-[opacity,transform,filter] duration-150 ease-in motion-reduce:transition-opacity"
      leave-to-class="opacity-0 scale-75 blur-[3px] motion-reduce:scale-100 motion-reduce:blur-0"
    >
      <svg
        v-if="!image"
        :key="icon.name"
        :data-icon="icon.name"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="1.5"
        stroke-linecap="round"
        stroke-linejoin="round"
        class="size-[38%]"
        :class="iconClass"
        aria-hidden="true"
      >
        <path v-for="path in icon.paths" :key="path" :d="path" />
      </svg>
    </Transition>
    <span
      v-if="label && !hasSwatch"
      class="absolute bottom-3 max-w-[80%] truncate rounded-1 bg-surface-base px-1.5 text-sm-medium leading-6 text-ink-gray-8 shadow-sm"
      :title="label"
    >
      {{ label }}
    </span>
  </div>
</template>
