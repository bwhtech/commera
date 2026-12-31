<script setup>
import { computed, onScopeDispose, ref, watch } from 'vue'
import handbag from '../../../assets/cloud/handbag.webp'
import mug from '../../../assets/cloud/mug.webp'
import shirt from '../../../assets/cloud/shirt.webp'
import sneaker from '../../../assets/cloud/sneaker.webp'
import { __ } from '../../../data/translation'

const props = defineProps({
  // Shows the finished stack: the merchant has seen it build, or has left the page while it did.
  isStill: { type: Boolean, default: false },
})

const PRODUCTS = [
  { image: handbag, name: __('Handbag') },
  { image: shirt, name: __('Red shirt') },
  { image: sneaker, name: __('Sneakers') },
  { image: mug, name: __('Blue mug') },
]
// The ids go on forever, and start here so the first card has two behind it.
const FIRST = PRODUCTS.length
const LAST_INDEX = PRODUCTS.length - 1
const LAST = FIRST + LAST_INDEX
const FIRST_ARRIVAL_MS = 800
const NEXT_ARRIVAL_MS = 1400
const DROP_MS = 600

const prefersStill = matchMedia('(prefers-reduced-motion: reduce)').matches
const newest = ref(props.isStill || prefersStill ? LAST : FIRST)
// Set only while a card drops: the dialog hides a page and shows it again, which would replay the drop.
const arriving = ref(null)

// The new one, the two behind it, and the one that fades out under them.
const cards = computed(() =>
  [3, 2, 1, 0]
    .map((depth) => ({ depth, id: newest.value - depth }))
    .map((card) => ({ ...card, ...PRODUCTS[card.id % PRODUCTS.length] })),
)

let timer = null
function arrive(left, delay) {
  timer = left
    ? setTimeout(() => {
        newest.value += 1
        arriving.value = newest.value
        setTimeout(() => (arriving.value = null), DROP_MS)
        arrive(left - 1, NEXT_ARRIVAL_MS)
      }, delay)
    : null
}

// One full round, so the stack rests on the same product again. A tap is not a hover, and must not start it.
function replay({ pointerType }) {
  if (pointerType === 'mouse' && !timer && !prefersStill) arrive(PRODUCTS.length, 0)
}

if (newest.value < LAST) arrive(LAST - FIRST, FIRST_ARRIVAL_MS)
onScopeDispose(() => clearTimeout(timer))

function settle() {
  clearTimeout(timer)
  timer = null
  arriving.value = null
  newest.value += LAST_INDEX - (newest.value % PRODUCTS.length)
}

watch(
  () => props.isStill,
  (isStill) => isStill && settle(),
)
</script>

<template>
  <div class="overflow-hidden" @pointerenter="replay">
    <div class="relative mx-auto mb-2.5 h-11 w-full max-w-64">
      <div
        v-for="card in cards"
        :key="card.id"
        class="notification absolute inset-0 flex items-center gap-2 rounded-5 border border-outline-gray-1 bg-surface-elevation-3 dark:border-outline-gray-3 px-1.5 shadow-sm"
        :class="{ 'is-new': card.id === arriving }"
        :data-depth="card.depth"
      >
        <img :src="card.image" alt="" class="size-8 shrink-0 rounded-4" />
        <div class="min-w-0">
          <p class="truncate font-medium text-ink-gray-9">{{ __('New order') }}</p>
          <p class="truncate text-ink-gray-6">{{ card.name }}</p>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.notification {
  transform-origin: bottom;
  transition: opacity 600ms theme('transitionTimingFunction.out-strong'), transform 600ms theme('transitionTimingFunction.out-strong');
}

.notification[data-depth='1'] {
  transform: translateY(0.375rem) scale(0.93);
}

.notification[data-depth='2'] {
  transform: translateY(0.75rem) scale(0.86);
}

.notification[data-depth='3'] {
  opacity: 0;
  transform: translateY(0.75rem) scale(0.8);
}

/* Only the edge of an older one shows, and no slice of its words. */
.notification > * {
  transition: opacity 120ms theme('transitionTimingFunction.out-strong');
}

.notification:not([data-depth='0']) > * {
  opacity: 0;
}

/* A new one drops in over the top edge, as on a phone. */
@media (prefers-reduced-motion: no-preference) {
  @starting-style {
    .notification.is-new[data-depth='0'] {
      transform: translateY(-5.5rem);
    }
  }
}
</style>
